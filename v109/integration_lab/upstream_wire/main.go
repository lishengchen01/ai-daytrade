// Uses upstream Smallstep serializers, not a handwritten wire JSON fixture.
// Only disposable test CSR and fixed fixture identity; no Apple attestation.
package main

import (
 "crypto/x509"
 "encoding/json"
 "io"
 "os"
 "time"

 "github.com/smallstep/certificates/webhook"
 "go.step.sm/crypto/x509util"
)

func run() error {
 var in struct {
  CSR []byte
  Now time.Time
 }
 d:=json.NewDecoder(io.LimitReader(os.Stdin,65536))
 if err:=d.Decode(&in);err!=nil{return err}
 csr,err:=x509.ParseCertificateRequest(in.CSR);if err!=nil{return err}
 if err=csr.CheckSignature();err!=nil{return err}
 att:=&webhook.AttestationData{PermanentIdentifier:"fixture-owner-device"}
 e,err:=webhook.NewRequestBody(webhook.WithX509CertificateRequest(csr),webhook.WithAttestationData(att));if err!=nil{return err}
 c:=&x509util.Certificate{
   Subject:x509util.Subject{CommonName:"fixture-owner-device"},
   PublicKey:csr.PublicKey,PublicKeyAlgorithm:csr.PublicKeyAlgorithm,
   KeyUsage:x509util.KeyUsage(x509.KeyUsageDigitalSignature),
   ExtKeyUsage:x509util.ExtKeyUsage{x509.ExtKeyUsageClientAuth},
   BasicConstraints:&x509util.BasicConstraints{IsCA:false,MaxPathLen:-1},
 }
 leaf:=c.GetCertificate()
 leaf.NotBefore=in.Now;leaf.NotAfter=in.Now.Add(30*time.Minute)
 f,err:=webhook.NewRequestBody(webhook.WithX509Certificate(c,leaf),webhook.WithAttestationData(att));if err!=nil{return err}
 for _,v:=range []*webhook.RequestBody{e,f}{
  v.Timestamp=in.Now;v.ProvisionerName="synthetic-apple-only"
 }
 return json.NewEncoder(os.Stdout).Encode([]*webhook.RequestBody{e,f})
}

func main(){if err:=run();err!=nil{panic(err)}}
