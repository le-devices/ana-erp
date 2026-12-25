# ana:description QR Code (ISO/IEC 18004) sem dependências: o texto vira a matriz de módulos para o PDF (DANFSE, DANFE, Pix)
# ana:kind library
"""QR Code model 2, byte mode, versions 1 to 40, error correction L, M, Q or H, the mask with the lowest penalty
(ISO/IEC 18004, section 7). Usage:

    from ana_lib.util import qr
    m = qr.encode("https://exemplo/consulta?chave=123", ecl="M")     # list of rows of booleans (True = dark)
    pdf.qr(450, 700, 90, m)                                          # ana_lib.util.pdf draws it with its quiet zone

Pure Python, no imports: the programs' sandbox runs it as it is. The test decodes the symbol on its own (format, mask,
codewords, Reed-Solomon by syndromes) and checks the published capacities."""

ECL = {"L": 0, "M": 1, "Q": 2, "H": 3}
FORMAT_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}

# Per error correction level (L, M, Q, H), by version (index 0 unused): codewords of error correction per block and
# number of blocks (ISO/IEC 18004, table 9).
ECC_PER_BLOCK = (
    (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30,
     30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28,
     28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    (-1, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30,
     30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (-1, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30,
     30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
)
BLOCKS = (
    (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19,
     19, 20, 21, 22, 24, 25),
    (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33,
     35, 37, 38, 40, 43, 45, 47, 49),
    (-1, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43,
     45, 48, 51, 53, 56, 59, 62, 65, 68),
    (-1, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51,
     54, 57, 60, 63, 66, 70, 74, 77, 81),
)


# ------------------------------------------------------------------ capacities
def raw_modules(version):
    """Modules available for data and error correction (everything but the function patterns and format/version)."""
    n = (16 * version + 128) * version + 64
    if version >= 2:
        align = version // 7 + 2
        n -= (25 * align - 10) * align - 55
        if version >= 7:
            n -= 36
    return n


def data_codewords(version, ecl):
    e = ECL[ecl]
    return raw_modules(version) // 8 - ECC_PER_BLOCK[e][version] * BLOCKS[e][version]


def byte_capacity(version, ecl):
    """How many bytes fit in byte mode (mode indicator 4 bits + character count 8 or 16 bits)."""
    return (data_codewords(version, ecl) * 8 - 4 - (8 if version <= 9 else 16)) // 8


# ------------------------------------------------------------------ Reed-Solomon over GF(256), polynomial 0x11D
def _mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(len(result)):
            result[j] = _mul(result[j], root)
            if j + 1 < len(result):
                result[j] ^= result[j + 1]
        root = _mul(root, 0x02)
    return result


def rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _mul(coef, factor)
    return result


# ------------------------------------------------------------------ encoding
def _codewords(data, version, ecl):
    """Data codewords of byte mode: mode, count, bytes, terminator, padding."""
    bits = []

    def put(value, n):
        bits.extend((value >> i) & 1 for i in range(n - 1, -1, -1))

    put(0b0100, 4)
    put(len(data), 8 if version <= 9 else 16)
    for b in data:
        put(b, 8)
    capacity = data_codewords(version, ecl) * 8
    put(0, min(4, capacity - len(bits)))
    put(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    return [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]


def interleave(data, version, ecl):
    """Data split in blocks, each with its error correction, interleaved (section 7.6)."""
    e = ECL[ecl]
    nblocks, ecc_len = BLOCKS[e][version], ECC_PER_BLOCK[e][version]
    raw = raw_modules(version) // 8
    short = nblocks - raw % nblocks
    short_len = raw // nblocks
    divisor = rs_divisor(ecc_len)
    blocks, k = [], 0
    for i in range(nblocks):
        dat = data[k:k + short_len - ecc_len + (0 if i < short else 1)]
        k += len(dat)
        ecc = rs_remainder(dat, divisor)
        if i < short:
            dat = dat + [0]
        blocks.append(dat + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != short_len - ecc_len or j >= short:
                out.append(blk[i])
    return out


def alignment_positions(version):
    if version == 1:
        return []
    n = version // 7 + 2
    step = 26 if version == 32 else (version * 4 + n * 2 + 1) // (n * 2 - 2) * 2
    size = version * 4 + 17
    return [6] + sorted(size - 7 - i * step for i in range(n - 1))


def format_bits(ecl, mask):
    data = FORMAT_BITS[ecl] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


def version_bits(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return version << 12 | rem


MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


class _Symbol:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.function = [[False] * self.size for _ in range(self.size)]

    def set(self, x, y, dark):
        self.dark[y][x] = dark
        self.function[y][x] = True

    def functions(self, ecl):
        s = self.size
        for i in range(s):
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self.set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = alignment_positions(self.version)
        last = len(pos) - 1
        for i, ax in enumerate(pos):
            for j, ay in enumerate(pos):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.format(ecl, 0)                   # reserved now, the real bits after the mask
        if self.version >= 7:
            bits = version_bits(self.version)
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = s - 11 + i % 3, i // 3
                self.set(a, b, bit)
                self.set(b, a, bit)

    def format(self, ecl, mask):
        s, bits = self.size, format_bits(ecl, mask)

        def bit(i):
            return (bits >> i) & 1 == 1
        for i in range(6):
            self.set(8, i, bit(i))
        self.set(8, 7, bit(6))
        self.set(8, 8, bit(7))
        self.set(7, 8, bit(8))
        for i in range(9, 15):
            self.set(14 - i, 8, bit(i))
        for i in range(8):
            self.set(s - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set(8, s - 15 + i, bit(i))
        self.set(8, s - 8, True)              # the dark module

    def place(self, codewords):
        s, i, total = self.size, 0, len(codewords) * 8
        right = s - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    upward = (right + 1) & 2 == 0
                    y = s - 1 - vert if upward else vert
                    if not self.function[y][x] and i < total:
                        self.dark[y][x] = (codewords[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def apply(self, mask):
        f = MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and f(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self):
        """N1 runs of five or more, N2 2×2 blocks, N3 finder-like patterns, N4 balance (section 7.8.3)."""
        s, m, score = self.size, self.dark, 0
        lines = m + [[m[y][x] for y in range(s)] for x in range(s)]
        finder = ([True, False, True, True, True, False, True, False, False, False, False],
                  [False, False, False, False, True, False, True, True, True, False, True])
        for line in lines:
            run, prev = 0, None
            for v in line:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, prev = 1, v
            if run >= 5:
                score += run - 2
            for k in range(s - 10):
                if line[k:k + 11] in finder:
                    score += 40
        for y in range(s - 1):
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    score += 3
        dark = sum(sum(row) for row in m)
        score += abs(dark * 20 - s * s * 10) // (s * s) * 10
        return score


def encode(text, ecl="M", min_version=1):
    """The symbol of the text (UTF-8, byte mode) in the smallest version that holds it: a square list of rows of
    booleans, True for a dark module, without the quiet zone."""
    if ecl not in ECL:
        raise ana.ParamError(f"nível de correção do QR Code {ecl}: use L, M, Q ou H", "ecl")
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    version = next((v for v in range(max(1, min_version), 41) if len(data) <= byte_capacity(v, ecl)), None)
    if version is None:
        raise ana.Error("QR_TOO_LONG", f"texto longo demais para um QR Code ({len(data)} bytes; no nível {ecl} cabem "
                                       f"{byte_capacity(40, ecl)}): encurte o texto ou use um nível de correção menor")
    sym = _Symbol(version)
    sym.functions(ecl)
    sym.place(interleave(_codewords(data, version, ecl), version, ecl))
    best = None
    for mask in range(8):
        sym.apply(mask)
        sym.format(ecl, mask)
        p = sym.penalty()
        if best is None or p < best[0]:
            best = (p, mask)
        sym.apply(mask)                       # undo (the format bits are rewritten by the next one)
    sym.apply(best[1])
    sym.format(ecl, best[1])
    return [row[:] for row in sym.dark]
