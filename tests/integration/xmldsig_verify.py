# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 072 (T-072-03): an independent check of the signatures the core makes — canonicalization by libxml2 (lxml,
C14N 1.0) and RSA by `cryptography`, nothing shared with the Erlang code. Used by the integration tests and runnable by
hand: python3 xmldsig_verify.py file.xml"""

import base64
import hashlib
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

DS = "http://www.w3.org/2000/09/xmldsig#"
NS = {"ds": DS}
SIG_ALG = {"http://www.w3.org/2000/09/xmldsig#rsa-sha1": hashes.SHA1(),
           "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256": hashes.SHA256()}
DIGEST = {"http://www.w3.org/2000/09/xmldsig#sha1": hashlib.sha1,
          "http://www.w3.org/2001/04/xmlenc#sha256": hashlib.sha256}


def _c14n(el):
    # libxml2 renders a spurious xmlns="" on the grandchildren when canonicalizing a subtree in place; serialized alone,
    # the subtree carries every namespace in scope (inclusive C14N) and is canonicalized as a whole document.
    alone = etree.fromstring(etree.tostring(el), etree.XMLParser(resolve_entities=False, no_network=True))
    return etree.tostring(alone, method="c14n", exclusive=False, with_comments=False)


def verify(xml: bytes):
    """Returns the certificate that signed (cryptography x509) or raises ValueError with the reason."""
    root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    sig = root.find(".//ds:Signature", NS)
    if sig is None:
        raise ValueError("sem assinatura")
    si = sig.find("ds:SignedInfo", NS)
    ref = si.find("ds:Reference", NS)
    transforms = [t.get("Algorithm") for t in ref.findall("ds:Transforms/ds:Transform", NS)]
    if transforms != ["http://www.w3.org/2000/09/xmldsig#enveloped-signature",
                      "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"]:
        raise ValueError(f"transformações inesperadas: {transforms}")
    uri = ref.get("URI")
    if uri and len(root.xpath("//*[@Id=$id]", id=uri[1:])) != 1:
        raise ValueError("referência não encontrada")
    # Enveloped-signature: the digest is over the referenced element without the Signature (work on a copy, keeping the
    # ancestors so the inherited namespaces are rendered the same).
    copy = etree.fromstring(etree.tostring(root))
    for s in copy.findall(".//ds:Signature", NS):
        s.getparent().remove(s)
    t = copy.xpath("//*[@Id=$id]", id=uri[1:])[0] if uri else copy
    digest = DIGEST[ref.find("ds:DigestMethod", NS).get("Algorithm")](_c14n(t)).digest()
    if base64.b64encode(digest).decode() != "".join(ref.findtext("ds:DigestValue", namespaces=NS).split()):
        raise ValueError("resumo não confere")
    cert = x509.load_der_x509_certificate(base64.b64decode(
        "".join(sig.findtext("ds:KeyInfo/ds:X509Data/ds:X509Certificate", namespaces=NS).split())))
    value = base64.b64decode("".join(sig.findtext("ds:SignatureValue", namespaces=NS).split()))
    alg = SIG_ALG[si.find("ds:SignatureMethod", NS).get("Algorithm")]
    cert.public_key().verify(value, _c14n(si), padding.PKCS1v15(), alg)   # raises InvalidSignature
    return cert


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f:
        c = verify(f.read())
    print("ok:", c.subject.rfc4514_string())
