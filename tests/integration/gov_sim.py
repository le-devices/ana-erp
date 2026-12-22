# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 072 (T-072-12): a government service simulator for the battery — standard library only.

HTTPS with a mandatory client certificate (the A1 of the test, issued by the test CA) and the NF-e web services in
SOAP 1.2 (layout 4.00): status (POST /status), authorization of one document (POST /authorize) and consultation by
access key (POST /consult). The scenario is chosen by the document itself, by a marker in <natOp>:

    SIM:autorizar  (default)  authorized, cStat 100, with a protocol
    SIM:rejeitar              rejected, cStat 225 (schema)
    SIM:perder                processed and authorized, but the connection is cut with no answer (the first time)
    SIM:fora                  cStat 108 (service paused) the first time, authorized after

Every authorization received is logged (data/gov.log, one JSON per line) so the tests check that a document lost on
the way was consulted and not sent again (CA-072-01).

Spec 059 (fase 1, etapa 2): the national NFS-e's API (Sefin Nacional), JSON under /sefin — POST /sefin/nfse (the
signed DPS, gzip + base64), GET and HEAD /sefin/dps/{id}, GET /sefin/nfse/{chave} and GET
/sefin/parametros_municipais/{municipio}/convenio. The same scenarios, by a marker anywhere in the DPS text; "fora"
answers HTTP 503 the first time. The rejection codes are the simulator's own (SIM…), never the Sefin's.

    python gov_sim.py <port> <server.pem> <server.key> <client-ca.pem> <data dir>
"""

import base64
import datetime
import gzip
import http.server
import json
import os
import re
import ssl
import sys
import threading
import xml.etree.ElementTree as ET

NFE = "http://www.portalfiscal.inf.br/nfe"
SOAP = "http://www.w3.org/2003/05/soap-envelope"
SPED = "http://www.sped.fazenda.gov.br/nfse"
LOCK = threading.Lock()
AUTHORIZED = {}          # key → protocol
NFSE_BY_DPS = {}         # DPS id → access key (NFS-e)
NFSE = {}                # access key → NFS-e XML
SEEN = {}                # (key, scenario) → times
COUNTER = [135260000000000]


def now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).replace(microsecond=0).isoformat()


def gz64(data):
    return base64.b64encode(gzip.compress(data)).decode()


def envelope(wsdl, inner):
    return (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="{SOAP}"><soap:Body>'
            f'<nfeResultMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/{wsdl}">{inner}</nfeResultMsg>'
            '</soap:Body></soap:Envelope>').encode()


def prot(key, cstat, motivo, nprot=None):
    n = f"<nProt>{nprot}</nProt>" if nprot else ""
    return (f'<protNFe versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic><chNFe>{key}</chNFe>'
            f'<dhRecbto>{now()}</dhRecbto>{n}<cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infProt></protNFe>')


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_path = None

    def log_message(self, fmt, *args):
        sys.stderr.write("gov_sim: " + fmt % args + "\n")

    def record(self, **entry):
        cert = self.connection.getpeercert() or {}
        entry["client"] = dict(x[0] for x in cert.get("subject", ())).get("commonName")
        with LOCK, open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def answer(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/soap+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def json_answer(self, status, obj=None):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        self.close_connection = True
        parts = self.path.split("?")[0].strip("/").split("/")
        if parts[:2] == ["sefin", "dps"] and len(parts) == 3:
            key = NFSE_BY_DPS.get(parts[2])
            self.record(action="nfse_consult", key=parts[2], known=key is not None, method=self.command)
            if key:
                self.json_answer(200, None if self.command == "HEAD" else {"chaveAcesso": key, "idDps": parts[2]})
            else:
                self.json_answer(404, None if self.command == "HEAD" else
                                 {"erros": [{"Codigo": "SIM404", "Descricao": "DPS não encontrada (simulador)"}]})
        elif parts[:2] == ["sefin", "nfse"] and len(parts) == 3:
            self.record(action="nfse_fetch", key=parts[2], known=parts[2] in NFSE)
            if parts[2] in NFSE:
                self.json_answer(200, {"chaveAcesso": parts[2], "nfseXmlGZipB64": gz64(NFSE[parts[2]])})
            else:
                self.json_answer(404, {"erros": [{"Codigo": "SIM404", "Descricao": "NFS-e não encontrada (simulador)"}]})
        elif parts[:2] == ["sefin", "parametros_municipais"] and parts[-1] == "convenio":
            self.record(action="nfse_status")
            self.json_answer(200, {"codigoMunicipio": parts[2], "aderenteAmbienteNacional": 1})
        else:
            self.send_error(404)

    do_HEAD = do_GET

    def nfse(self, raw):
        """POST /sefin/nfse: the DPS, signed, compressed and in base64 — the NFS-e generated synchronously."""
        try:
            dps = gzip.decompress(base64.b64decode(json.loads(raw)["dpsXmlGZipB64"]))
            root = ET.fromstring(dps)
        except Exception:
            self.json_answer(400, {"erros": [{"Codigo": "SIM400", "Descricao": "pedido ilegível (simulador)"}]})
            return
        inf = root.find(f".//{{{SPED}}}infDPS")
        dps_id = inf.get("Id") if inf is not None else ""
        signed = b"<Signature" in dps and b"<SignatureValue>" in dps
        m = re.search(r"SIM:(\w+)", " ".join(root.itertext()))
        scenario = m.group(1) if m else "autorizar"
        with LOCK:
            times = SEEN.get((dps_id, scenario), 0) + 1
            SEEN[(dps_id, scenario)] = times
        self.record(action="nfse_submit", key=dps_id, scenario=scenario, signed=signed, time=times)
        if not signed:
            self.json_answer(400, {"erros": [{"Codigo": "SIM297", "Descricao": "Assinatura ausente ou inválida (simulador)"}]})
        elif dps_id in NFSE_BY_DPS:
            self.json_answer(400, {"erros": [{"Codigo": "SIM204", "Descricao": "DPS já convertida em NFS-e (simulador)"}]})
        elif scenario == "rejeitar":
            self.json_answer(400, {"erros": [{"Codigo": "SIM225", "Descricao": "Rejeição simulada da DPS",
                                              "Complemento": "código de tributação nacional inexistente"}]})
        elif scenario == "fora" and times == 1:
            self.json_answer(503)
        else:
            with LOCK:
                COUNTER[0] += 1
                n = COUNTER[0] % 10 ** 13
                key = f"{dps_id[3:10]}22{dps_id[11:25]}{n:013d}{datetime.date.today():%y%m}{n % 10 ** 9:09d}1"
                NFSE_BY_DPS[dps_id] = key
                NFSE[key] = (f'<NFSe xmlns="{SPED}" versao="1.01"><infNFSe Id="NFS{key}"><nNFSe>{n}</nNFSe>'
                             f'<dhProc>{now()}</dhProc>{dps.decode()}</infNFSe></NFSe>').encode()
            if scenario == "perder" and times == 1:
                self.connection.close()               # generated, and the answer is lost on the way
                return
            self.json_answer(201, {"chaveAcesso": key, "idDps": dps_id, "nfseXmlGZipB64": gz64(NFSE[key])})

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(size)
        self.close_connection = True
        if self.path == "/sefin/nfse":
            self.nfse(raw)
            return
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            self.send_error(400)
            return
        if self.path == "/status":
            self.record(action="status")
            self.answer(envelope("NFeStatusServico4",
                                 f'<retConsStatServ versao="4.00" xmlns="{NFE}"><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic>'
                                 f'<cStat>107</cStat><xMotivo>Serviço em Operação</xMotivo><cUF>35</cUF>'
                                 f'<dhRecbto>{now()}</dhRecbto><tMed>1</tMed></retConsStatServ>'))
        elif self.path == "/authorize":
            self.authorize(root, raw)
        elif self.path == "/consult":
            key = (root.findtext(f".//{{{NFE}}}chNFe") or "").strip()
            self.record(action="consult", key=key, known=key in AUTHORIZED)
            if key in AUTHORIZED:
                inner = (f'<retConsSitNFe versao="4.00" xmlns="{NFE}"><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic>'
                         f'<cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo><cUF>35</cUF>'
                         f'<dhRecbto>{now()}</dhRecbto><chNFe>{key}</chNFe>'
                         f'{prot(key, 100, "Autorizado o uso da NF-e", AUTHORIZED[key])}</retConsSitNFe>')
            else:
                inner = (f'<retConsSitNFe versao="4.00" xmlns="{NFE}"><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic>'
                         f'<cStat>217</cStat><xMotivo>Rejeição: NF-e não consta na base de dados da SEFAZ</xMotivo>'
                         f'<cUF>35</cUF><dhRecbto>{now()}</dhRecbto><chNFe>{key}</chNFe></retConsSitNFe>')
            self.answer(envelope("NFeConsultaProtocolo4", inner))
        else:
            self.send_error(404)

    def authorize(self, root, raw):
        inf = root.find(f".//{{{NFE}}}infNFe")
        key = (inf.get("Id") or "")[3:] if inf is not None else ""
        signed = b"<Signature" in raw and b"<SignatureValue>" in raw
        nat = root.findtext(f".//{{{NFE}}}natOp") or ""
        m = re.search(r"SIM:(\w+)", nat)
        scenario = m.group(1) if m else "autorizar"
        with LOCK:
            times = SEEN.get((key, scenario), 0) + 1
            SEEN[(key, scenario)] = times
        self.record(action="authorize", key=key, scenario=scenario, signed=signed, time=times)
        lot = (f'<retEnviNFe versao="4.00" xmlns="{NFE}"><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic>'
               f'<cStat>104</cStat><xMotivo>Lote processado</xMotivo><cUF>35</cUF><dhRecbto>{now()}</dhRecbto>')
        if not signed:
            body = lot + prot(key, 297, "Rejeição: Assinatura difere do calculado") + "</retEnviNFe>"
        elif key in AUTHORIZED:
            body = lot + prot(key, 204, "Rejeição: Duplicidade de NF-e") + "</retEnviNFe>"
        elif scenario == "rejeitar":
            body = lot + prot(key, 225, "Rejeição: Falha no Schema XML da NFe") + "</retEnviNFe>"
        elif scenario == "fora" and times == 1:
            body = (f'<retEnviNFe versao="4.00" xmlns="{NFE}"><tpAmb>2</tpAmb><verAplic>SIM-1</verAplic>'
                    f'<cStat>108</cStat><xMotivo>Serviço Paralisado Momentaneamente (curto prazo)</xMotivo>'
                    f'<cUF>35</cUF><dhRecbto>{now()}</dhRecbto></retEnviNFe>')
        else:
            with LOCK:
                COUNTER[0] += 1
                AUTHORIZED[key] = str(COUNTER[0])
            if scenario == "perder" and times == 1:
                # Processed, and the answer is lost on the way: the connection is cut with nothing written.
                self.connection.close()
                return
            body = lot + prot(key, 100, "Autorizado o uso da NF-e", AUTHORIZED[key]) + "</retEnviNFe>"
        self.answer(envelope("NFeAutorizacao4", body))


def main():
    port, cert, key, client_ca, data = sys.argv[1:6]
    os.makedirs(data, exist_ok=True)
    Handler.log_path = os.path.join(data, "gov.log")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(client_ca)
    server = http.server.ThreadingHTTPServer(("0.0.0.0", int(port)), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    print(f"gov_sim on {port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
