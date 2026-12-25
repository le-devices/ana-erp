# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 (D7, RF-059-07): the QR Code of the DANFSE (ana_lib.util.qr). The symbol is read back here by a decoder of
its own — format bits, mask, codewords in the zigzag order, blocks, Reed-Solomon checked by syndromes with its own
GF(256) tables, byte mode — and the library's capacities are checked against the values published in ISO/IEC 18004."""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runtime_errors import ana_for, Error  # noqa: E402  (the runtime's own error classes, only in util.qr: L-094)

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = os.path.join(HERE, "..", "..", "priv", "programs")


def load(name):
    m = types.ModuleType(name)
    with open(os.path.join(PROGRAMS, f"{name}.py"), encoding="utf-8") as f:
        exec(compile(f.read(), name, "exec"), m.__dict__)
    return m


qr = load("util.qr")
ana_for(qr)

# GF(256) with 0x11D, by log/antilog tables (independent of the library's multiplication).
EXP, LOG = [0] * 512, [0] * 256
_v = 1
for _i in range(255):
    EXP[_i] = _v
    LOG[_v] = _i
    _v <<= 1
    if _v & 0x100:
        _v ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def gf_mul(a, b):
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def syndromes(block, n_ecc):
    """c(α^i) for i in 0..n_ecc-1 of a codeword whose first byte is the highest degree: all zero when it is valid."""
    out = []
    for i in range(n_ecc):
        s = 0
        for c in block:
            s = gf_mul(s, EXP[i]) ^ c
        out.append(s)
    return out


MASKS = (lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0, lambda x, y: (x + y) % 3 == 0,
         lambda x, y: (x // 3 + y // 2) % 2 == 0, lambda x, y: x * y % 2 + x * y % 3 == 0,
         lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0, lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0)


def decode(m, case):
    """The text of a symbol; asserts every block's Reed-Solomon on the way."""
    size = len(m)
    version = (size - 17) // 4
    # Format, first copy: bits 0..5 down column 8, then (8,7), (8,8), (7,8), then 9..14 along row 8 to the left.
    pos = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    raw = sum(int(m[y][x]) << i for i, (x, y) in enumerate(pos))
    matches = [(e, k) for e in "LMQH" for k in range(8) if qr.format_bits(e, k) == raw]
    case.assertEqual(len(matches), 1, "bits de formato ilegíveis")
    ecl, mask = matches[0]
    # Second copy agrees.
    pos2 = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
    case.assertEqual(sum(int(m[y][x]) << i for i, (x, y) in enumerate(pos2)), raw)
    sym = qr._Symbol(version)
    sym.functions(ecl)
    bits = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = (right + 1) & 2 == 0
        for vert in range(size):
            y = size - 1 - vert if upward else vert
            for x in (right, right - 1):
                if not sym.function[y][x]:
                    bits.append(int(m[y][x] ^ MASKS[mask](x, y)))
        right -= 2
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - len(bits) % 8, 8)]
    e = "LMQH".index(ecl)
    nblocks, n_ecc = qr.BLOCKS[e][version], qr.ECC_PER_BLOCK[e][version]
    total = len(words)
    short_len = total // nblocks
    n_short = nblocks - total % nblocks
    data_lens = [short_len - n_ecc + (0 if i < n_short else 1) for i in range(nblocks)]
    blocks = [[] for _ in range(nblocks)]
    k = 0
    for i in range(max(data_lens)):
        for b in range(nblocks):
            if i < data_lens[b]:
                blocks[b].append(words[k])
                k += 1
    for i in range(n_ecc):
        for b in range(nblocks):
            blocks[b].append(words[k])
            k += 1
    data = []
    for b, blk in enumerate(blocks):
        case.assertEqual(syndromes(blk, n_ecc), [0] * n_ecc, f"bloco {b} com correção de erro inválida")
        data += blk[:data_lens[b]]
    stream = "".join(f"{w:08b}" for w in data)
    case.assertEqual(stream[:4], "0100", "modo byte")
    count_bits = 8 if version <= 9 else 16
    n = int(stream[4:4 + count_bits], 2)
    body = stream[4 + count_bits:4 + count_bits + 8 * n]
    return bytes(int(body[i:i + 8], 2) for i in range(0, len(body), 8)).decode("utf-8"), version, ecl


class TestQrCode(unittest.TestCase):
    def test_capacities_are_the_published_ones(self):
        # ISO/IEC 18004, table 7: bytes in byte mode.
        published = {"M": (14, 26, 42, 62, 84, 106, 122, 152, 180, 213), "L": (17, 32, 53, 78, 106, 134, 154, 192, 230, 271),
                     "H": (7, 14, 24, 34, 44, 58, 64, 84, 98, 119)}
        for ecl, caps in published.items():
            self.assertEqual(tuple(qr.byte_capacity(v, ecl) for v in range(1, 11)), caps, ecl)
        self.assertEqual(qr.byte_capacity(40, "L"), 2953)
        self.assertEqual(qr.byte_capacity(40, "H"), 1273)

    def test_format_and_version_bits_are_the_published_ones(self):
        self.assertEqual(f"{qr.format_bits('M', 0):015b}", "101010000010010")
        self.assertEqual(f"{qr.format_bits('L', 0):015b}", "111011111000100")
        self.assertEqual(f"{qr.format_bits('H', 7):015b}", "000100000111011")
        self.assertEqual(qr.version_bits(7), 0x07C94)
        self.assertEqual(qr.version_bits(40), 0x28C69)
        self.assertEqual(qr.alignment_positions(7), [6, 22, 38])
        self.assertEqual(qr.alignment_positions(32), [6, 34, 60, 86, 112, 138])

    def test_the_symbol_reads_back(self):
        for text, ecl in (("https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=35503082212345678000195000000000000012612000000011", "M"),
                          ("ANA", "L"), ("Serviço de calibração — ç ã é", "Q"), ("x" * 200, "M"), ("chave" * 60, "H")):
            m = qr.encode(text, ecl)
            got, version, level = decode(m, self)
            self.assertEqual((got, level), (text, ecl))
            self.assertEqual(len(m), version * 4 + 17)
            if version >= 7:            # the version information, both copies
                s = len(m)
                a = sum(int(m[i // 3][s - 11 + i % 3]) << i for i in range(18))
                b = sum(int(m[s - 11 + i % 3][i // 3]) << i for i in range(18))
                self.assertEqual((a, b), (qr.version_bits(version),) * 2)

    def test_finders_timing_and_the_dark_module(self):
        m = qr.encode("ANA ERP", "M")
        s = len(m)
        for ox, oy in ((0, 0), (s - 7, 0), (0, s - 7)):
            ring = [m[oy][ox + i] for i in range(7)] + [m[oy + 6][ox + i] for i in range(7)]
            self.assertTrue(all(ring))
            self.assertTrue(all(m[oy + 2 + i][ox + 2 + j] for i in range(3) for j in range(3)))
            self.assertFalse(any(m[oy + 1][ox + 1 + i] for i in range(5)))
        self.assertEqual([m[6][x] for x in range(8, s - 8)], [x % 2 == 0 for x in range(8, s - 8)])
        self.assertTrue(m[s - 8][8])

    def test_a_real_reader_reads_it_where_there_is_one(self):
        """Another implementation (OpenCV), where installed: the symbols of a DANFSE read as they were written."""
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV não instalado aqui")
        reader = cv2.QRCodeDetector()

        def image(mat, scale):
            n, q = len(mat), 4
            im = np.full(((n + 2 * q) * scale,) * 2, 255, np.uint8)
            for y, row in enumerate(mat):
                for x, dark in enumerate(row):
                    if dark:
                        im[(y + q) * scale:(y + q + 1) * scale, (x + q) * scale:(x + q + 1) * scale] = 0
            return im
        for text in ("https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=35503082212345678000195000000000000012612000000011",
                     "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=41069022398765432000187000000000000123412000000999"):
            mat = qr.encode(text, "M")
            self.assertTrue(any(reader.detectAndDecode(image(mat, s))[0] == text for s in (6, 10)), text)

    def test_too_long_is_refused(self):
        # Issue #182 (L-108): a business code and how to fix it, never a generic error.
        with self.assertRaises(Error) as e:
            qr.encode("x" * 3000, "L")
        self.assertEqual(e.exception.code, "QR_TOO_LONG")
        self.assertIn("2953", e.exception.message)                      # what fits at level L, version 40

    def test_an_unknown_correction_level_is_a_parameter(self):
        with self.assertRaises(Error) as e:
            qr.encode("ANA", "X")
        self.assertEqual((e.exception.code, e.exception.data), ("INVALID_PARAMETER", {"field": "ecl"}))

    def test_the_pdf_draws_one_square_per_dark_module(self):
        pdf = load("util.pdf")
        m = qr.encode("ANA", "M")
        doc = pdf.Pdf("t")
        doc.qr(400, 700, 100, m)
        ops = doc.pages[-1][-1]
        self.assertEqual(ops.count(b" re"), sum(sum(r) for r in m))
        self.assertTrue(ops.endswith(b" f"))
        self.assertTrue(doc.build().startswith(b"%PDF-1.4"))


if __name__ == "__main__":
    unittest.main()
