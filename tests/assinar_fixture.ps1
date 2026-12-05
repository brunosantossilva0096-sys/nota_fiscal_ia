param([string]$Arquivo)
# Chave efêmera de teste. Não consulta o repositório de certificados do usuário.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$doc = [System.Xml.XmlDocument]::new()
$doc.PreserveWhitespace = $true
$doc.Load($Arquivo)
$key = [System.Security.Cryptography.RSA]::Create(2048)
$request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=Fixture Local', $key, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$cert = $request.CreateSelfSigned([DateTimeOffset]::Now.AddDays(-1), [DateTimeOffset]::Now.AddDays(1))
$sx = [System.Security.Cryptography.Xml.SignedXml]::new($doc)
$sx.SigningKey = $key
$ref = [System.Security.Cryptography.Xml.Reference]::new('#' + $doc.DocumentElement.FirstChild.GetAttribute('Id'))
$sx.AddReference($ref)
$sx.KeyInfo.AddClause([System.Security.Cryptography.Xml.KeyInfoX509Data]::new($cert))
$sx.ComputeSignature()
[void]$doc.DocumentElement.AppendChild($doc.ImportNode($sx.GetXml(),$true))
$doc.Save($Arquivo)
$cert.Dispose()
$key.Dispose()
