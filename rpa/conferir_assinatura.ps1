param([Parameter(Mandatory=$true)][string]$Arquivo)
$ErrorActionPreference = 'Stop'
# SignedXml verifica o digest da referência e a assinatura pelo certificado
# contido no XML. Não é validação da cadeia ICP-Brasil nem identidade do operador.
Add-Type -AssemblyName System.Security
$doc = New-Object System.Xml.XmlDocument
$doc.PreserveWhitespace = $true
$doc.XmlResolver = $null
$settings = New-Object System.Xml.XmlReaderSettings
$settings.DtdProcessing = [System.Xml.DtdProcessing]::Prohibit
$reader = [System.Xml.XmlReader]::Create($Arquivo, $settings)
try { $doc.Load($reader) } finally { $reader.Dispose() }
$ns = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
$ns.AddNamespace('n','http://www.sped.fazenda.gov.br/nfse')
$ns.AddNamespace('ds','http://www.w3.org/2000/09/xmldsig#')
$parts = $doc.SelectNodes('/n:NFSe/n:infNFSe',$ns)
$signatures = $doc.SelectNodes('/n:NFSe/ds:Signature',$ns)
if ($parts.Count -ne 1 -or $signatures.Count -ne 1) { throw 'Assinatura da NFS-e ausente ou ambigua.' }
$id = $parts[0].GetAttribute('Id')
if ($id -notmatch '^NFS[0-9]{50}$') { throw 'Chave de acesso invalida.' }
if ($doc.SelectNodes("//*[@Id='$id' or @id='$id' or @ID='$id']").Count -ne 1) { throw 'Id ambiguo.' }
$sx = New-Object System.Security.Cryptography.Xml.SignedXml($doc)
$sx.Resolver = $null
$sx.LoadXml($signatures[0])
$refs = $sx.SignedInfo.References
if ($refs.Count -ne 1 -or $refs[0].Uri -cne ('#' + $id)) { throw 'Referencia inesperada.' }
foreach ($transform in $signatures[0].SelectNodes('ds:SignedInfo/ds:Reference/ds:Transforms/ds:Transform',$ns)) {
  if ($transform.GetAttribute('Algorithm') -notin @('http://www.w3.org/2000/09/xmldsig#enveloped-signature','http://www.w3.org/TR/2001/REC-xml-c14n-20010315','http://www.w3.org/2001/10/xml-exc-c14n#')) { throw 'Transformacao inesperada.' }
}
$certNode = $signatures[0].SelectSingleNode('ds:KeyInfo/ds:X509Data/ds:X509Certificate',$ns)
if (-not $certNode) { throw 'Certificado ausente.' }
$cert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new([Convert]::FromBase64String($certNode.InnerText))
if (-not $sx.CheckSignature($cert,$true)) { throw 'Assinatura invalida.' }
Write-Output $cert.Thumbprint
