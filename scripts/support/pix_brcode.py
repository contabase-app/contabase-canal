"""Validate PIX BR Code payloads and read the payload encoded in the QR PNG.

The support page has two public representations of the same static PIX charge:
the BR Code copied by the browser and the QR Code image. This module keeps
them tied together without adding a QR or image dependency:

- ``validate_br_code`` parses the EMV payload, checks the PIX fields and the
  CRC16-CCITT checksum.
- ``decode_qr_payload`` reads the reviewed PNG (8-bit RGB/RGBA/grayscale,
  non-interlaced, QR version 8) and returns the exact text encoded in it.

The decoder intentionally supports only the QR version used by the approved
asset. A different QR must be reviewed and the decoder updated together with
the asset; silently accepting an unknown layout would defeat the check.
"""

from __future__ import annotations

import binascii
import struct
import unicodedata
import zlib

QR_VERSION = 8
QR_SIZE = 4 * QR_VERSION + 17
ALIGNMENT_CENTERS = (6, 24, 42)
ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
# Format-info ECC bits: 0 = M, 1 = L, 2 = H, 3 = Q.
# Each group is (number of blocks, total codewords, data codewords).
BLOCKS = {
    0: ((2, 60, 38), (2, 61, 39)),
    1: ((2, 121, 97),),
    2: ((4, 40, 14), (2, 41, 15)),
    3: ((4, 40, 18), (2, 41, 19)),
}
TOP_LEVEL_TAGS = {"00", "01", "26", "52", "53", "58", "59", "60", "62", "63"}


class PixCodeError(ValueError):
    """The payload or the QR image is not the approved PIX BR Code."""


def crc16_ccitt(payload: bytes) -> str:
    """Return the CRC16-CCITT (poly 0x1021, init 0xFFFF) as four hex digits."""

    crc = 0xFFFF
    for byte in payload:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _parse_tlv(data: bytes, label: str) -> list[tuple[str, bytes]]:
    fields: list[tuple[str, bytes]] = []
    offset = 0
    while offset < len(data):
        if offset + 4 > len(data):
            raise PixCodeError(f"{label}: campo truncado no deslocamento {offset}.")
        tag = data[offset : offset + 2]
        length = data[offset + 2 : offset + 4]
        if not (tag.isdigit() and length.isdigit()):
            raise PixCodeError(f"{label}: tag ou comprimento não numérico.")
        size = int(length)
        start = offset + 4
        end = start + size
        if end > len(data):
            raise PixCodeError(f"{label}: campo {tag.decode()} excede o payload.")
        fields.append((tag.decode(), data[start:end]))
        offset = end
    return fields


def _single(fields: list[tuple[str, bytes]], tag: str, label: str) -> bytes:
    values = [value for field_tag, value in fields if field_tag == tag]
    if len(values) != 1:
        raise PixCodeError(f"{label}: campo {tag} deve aparecer exatamente uma vez.")
    return values[0]


def _ascii(value: bytes, label: str) -> str:
    try:
        return value.decode("ascii")
    except UnicodeDecodeError as error:
        raise PixCodeError(f"{label} deve conter apenas ASCII.") from error


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return normalized.encode("ascii", "ignore").decode("ascii")


def validate_br_code(br_code: object, key: object, description: object = "") -> dict[str, str]:
    """Validate a static PIX BR Code and return its public fields.

    The key and description from the configuration must match the payload.
    The receiver name is preserved exactly as encoded because the QR uses the
    abbreviated public name while the page may display the full name.
    """

    if not isinstance(br_code, str) or not br_code:
        raise PixCodeError("pix.br_code deve conter o BR Code completo.")
    if br_code != br_code.strip():
        raise PixCodeError("pix.br_code não pode ter espaços nas extremidades.")
    try:
        raw = br_code.encode("ascii")
    except UnicodeEncodeError as error:
        raise PixCodeError("pix.br_code deve conter apenas ASCII.") from error
    if any(byte < 32 or byte == 127 for byte in raw):
        raise PixCodeError("pix.br_code não pode conter caracteres de controle.")
    if len(raw) > 1024:
        raise PixCodeError("pix.br_code excede o tamanho máximo aceito.")

    fields = _parse_tlv(raw, "BR Code")
    tags = [tag for tag, _ in fields]
    if len(tags) != len(set(tags)):
        raise PixCodeError("BR Code contém campos duplicados.")
    if any(tag == "54" for tag, _ in fields):
        raise PixCodeError("BR Code deve manter o valor livre, sem o campo 54.")
    unknown = set(tags) - TOP_LEVEL_TAGS
    if unknown:
        raise PixCodeError(f"BR Code contém campos desconhecidos: {', '.join(sorted(unknown))}.")

    if _single(fields, "00", "BR Code") != b"01":
        raise PixCodeError("BR Code deve declarar o formato de payload 01.")
    if _single(fields, "01", "BR Code") != b"11":
        raise PixCodeError("BR Code deve ser estático (campo 01 igual a 11).")

    merchant = _parse_tlv(_single(fields, "26", "BR Code"), "Conta do recebedor")
    merchant_tags = {tag for tag, _ in merchant}
    if merchant_tags - {"00", "01", "02"}:
        raise PixCodeError("Conta do recebedor contém campos PIX desconhecidos.")
    if _single(merchant, "00", "Conta do recebedor") != b"br.gov.bcb.pix":
        raise PixCodeError("Conta do recebedor deve usar a GUI br.gov.bcb.pix.")
    payload_key = _ascii(_single(merchant, "01", "Conta do recebedor"), "Chave PIX")
    try:
        configured_key = str(key).encode("ascii").decode("ascii")
    except UnicodeEncodeError as error:
        raise PixCodeError("A chave PIX da configuração deve conter apenas ASCII.") from error
    if payload_key != configured_key:
        raise PixCodeError("A chave PIX do BR Code não corresponde a pix.key.")

    payload_description = ""
    description_values = [value for tag, value in merchant if tag == "02"]
    if len(description_values) > 1:
        raise PixCodeError("Descrição PIX duplicada no BR Code.")
    if description_values:
        if len(description_values[0]) > 72:
            raise PixCodeError("Descrição PIX excede 72 caracteres.")
        payload_description = _ascii(description_values[0], "Descrição PIX")
    configured_description = str(description or "").strip()
    if _fold(configured_description) != payload_description:
        raise PixCodeError("A descrição do BR Code não corresponde a pix.description.")

    if _single(fields, "52", "BR Code") != b"0000":
        raise PixCodeError("BR Code deve usar a moeda 0000 (BRL).")
    if _single(fields, "53", "BR Code") != b"986":
        raise PixCodeError("BR Code deve usar o país/moeda 986.")
    if _single(fields, "58", "BR Code") != b"BR":
        raise PixCodeError("BR Code deve usar o país BR.")

    holder = _ascii(_single(fields, "59", "BR Code"), "Recebedor")
    if not holder or len(holder) > 25:
        raise PixCodeError("Recebedor do BR Code deve ter entre 1 e 25 caracteres.")
    city = _ascii(_single(fields, "60", "BR Code"), "Cidade")
    if not city or len(city) > 15:
        raise PixCodeError("Cidade do BR Code deve ter entre 1 e 15 caracteres.")

    additional = _parse_tlv(_single(fields, "62", "BR Code"), "Campo adicional")
    additional_tags = {tag for tag, _ in additional}
    if additional_tags - {"05"}:
        raise PixCodeError("Campo adicional do BR Code contém dados desconhecidos.")
    txid = _ascii(_single(additional, "05", "Campo adicional"), "TXID")
    if txid != "***":
        raise PixCodeError("BR Code estático deve usar o TXID ***.")

    checksum_value = _ascii(_single(fields, "63", "BR Code"), "CRC")
    if len(checksum_value) != 4 or any(
        character not in "0123456789abcdefABCDEF" for character in checksum_value
    ):
        raise PixCodeError("CRC deve ter quatro caracteres hexadecimais.")
    if raw[-8:-4] != b"6304":
        raise PixCodeError("O campo 63 deve encerrar o BR Code com o prefixo 6304.")
    expected = crc16_ccitt(raw[:-4])
    if checksum_value.upper() != expected:
        raise PixCodeError(f"CRC16 inválido: esperado {expected}, encontrado {checksum_value}.")

    return {
        "key": payload_key,
        "description": payload_description,
        "holder": holder,
        "city": city,
        "txid": txid,
        "crc": checksum_value.upper(),
    }


def _read_png(png: bytes) -> tuple[int, int, int, list[bytearray]]:
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise PixCodeError("O QR Code não é um PNG.")
    offset = 8
    width = height = 0
    bit_depth = color_type = interlace = -1
    compressed = bytearray()
    while offset + 12 <= len(png):
        length = struct.unpack(">I", png[offset : offset + 4])[0]
        kind = png[offset + 4 : offset + 8]
        payload = png[offset + 8 : offset + 8 + length]
        if offset + 12 + length > len(png):
            raise PixCodeError("Bloco PNG truncado.")
        expected_crc = struct.unpack(">I", png[offset + 8 + length : offset + 12 + length])[0]
        if binascii.crc32(kind + payload) & 0xFFFFFFFF != expected_crc:
            raise PixCodeError("Bloco PNG com CRC inválido.")
        if kind == b"IHDR":
            if length != 13:
                raise PixCodeError("Cabeçalho PNG inválido.")
            width, height, bit_depth, color_type, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            if compression != 0 or filtering != 0:
                raise PixCodeError("PNG com compressão ou filtro não suportado.")
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break
        offset += 12 + length
    if width < 1 or height < 1:
        raise PixCodeError("PNG sem cabeçalho IHDR.")
    if bit_depth != 8 or color_type not in {0, 2, 6} or interlace != 0:
        raise PixCodeError("O QR Code deve ser PNG de 8 bits, RGB/RGBA/cinza, sem entrelaçamento.")
    channels = {0: 1, 2: 3, 6: 4}[color_type]
    try:
        raw = zlib.decompress(bytes(compressed))
    except zlib.error as error:
        raise PixCodeError("Não foi possível descomprimir o PNG.") from error
    stride = width * channels
    if len(raw) != (stride + 1) * height:
        raise PixCodeError("Dados do PNG com tamanho inesperado.")
    rows: list[bytearray] = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        line = bytearray(raw[offset : offset + stride])
        offset += stride
        if filter_type == 1:
            for index in range(stride):
                left = line[index - channels] if index >= channels else 0
                line[index] = (line[index] + left) & 0xFF
        elif filter_type == 2:
            for index in range(stride):
                line[index] = (line[index] + previous[index]) & 0xFF
        elif filter_type == 3:
            for index in range(stride):
                left = line[index - channels] if index >= channels else 0
                line[index] = (line[index] + ((left + previous[index]) >> 1)) & 0xFF
        elif filter_type == 4:
            for index in range(stride):
                left = line[index - channels] if index >= channels else 0
                up = previous[index]
                upper_left = previous[index - channels] if index >= channels else 0
                estimate = left + up - upper_left
                distance_left = abs(estimate - left)
                distance_up = abs(estimate - up)
                distance_upper_left = abs(estimate - upper_left)
                if distance_left <= distance_up and distance_left <= distance_upper_left:
                    predictor = left
                elif distance_up <= distance_upper_left:
                    predictor = up
                else:
                    predictor = upper_left
                line[index] = (line[index] + predictor) & 0xFF
        elif filter_type != 0:
            raise PixCodeError(f"Filtro PNG desconhecido: {filter_type}.")
        rows.append(line)
        previous = line
    return width, height, channels, rows


def _is_dark(row: bytearray, x: int, channels: int) -> bool:
    index = x * channels
    if channels == 1:
        luminance = row[index]
    else:
        red, green, blue = row[index], row[index + 1], row[index + 2]
        if channels == 4:
            alpha = row[index + 3]
            if alpha < 255:
                red = (red * alpha + 255 * (255 - alpha)) // 255
                green = (green * alpha + 255 * (255 - alpha)) // 255
                blue = (blue * alpha + 255 * (255 - alpha)) // 255
        luminance = (299 * red + 587 * green + 114 * blue) // 1000
    return luminance < 128


def _format_bits(matrix: list[list[int]], size: int) -> int:
    first = 0
    positions = [(8, index) for index in range(6)]
    positions += [(8, 7), (8, 8), (7, 8)]
    positions += [(14 - index, 8) for index in range(9, 15)]
    for row, column in positions:
        first = (first << 1) | matrix[row][column]

    second = 0
    positions = [(size - 1 - index, 8) for index in range(7)]
    positions += [(8, size - 8 + index) for index in range(8)]
    for row, column in positions:
        second = (second << 1) | matrix[row][column]
    if first != second:
        raise PixCodeError("As duas cópias da informação de formato do QR divergem.")
    return first


def _bch_format(data: int) -> int:
    remainder = data << 10
    generator = 0x537
    for shift in range(4, -1, -1):
        if remainder & (1 << (shift + 10)):
            remainder ^= generator << shift
    return ((data << 10) | remainder) ^ 0x5412


def _function_mask(size: int) -> list[list[bool]]:
    function = [[False] * size for _ in range(size)]

    def fill(top: int, left: int, bottom: int, right: int) -> None:
        for row in range(top, bottom + 1):
            for column in range(left, right + 1):
                function[row][column] = True

    fill(0, 0, 8, 8)
    fill(0, size - 8, 8, size - 1)
    fill(size - 8, 0, size - 1, 8)
    fill(6, 0, 6, size - 1)
    fill(0, 6, size - 1, 6)
    for row in ALIGNMENT_CENTERS:
        for column in ALIGNMENT_CENTERS:
            if (row, column) in {(6, 6), (6, size - 7), (size - 7, 6)}:
                continue
            fill(row - 2, column - 2, row + 2, column + 2)
    fill(0, size - 11, 5, size - 9)
    fill(size - 11, 0, size - 9, 5)
    function[size - 8][8] = True
    return function


def _mask_bit(mask: int, row: int, column: int) -> bool:
    if mask == 0:
        return (row + column) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return column % 3 == 0
    if mask == 3:
        return (row + column) % 3 == 0
    if mask == 4:
        return (row // 2 + column // 3) % 2 == 0
    if mask == 5:
        return (row * column) % 2 + (row * column) % 3 == 0
    if mask == 6:
        return ((row * column) % 2 + (row * column) % 3) % 2 == 0
    return ((row + column) % 2 + (row * column) % 3) % 2 == 0


def _parse_segments(data: bytes) -> str:
    bits: list[int] = []
    for byte in data:
        for shift in range(7, -1, -1):
            bits.append((byte >> shift) & 1)
    position = 0
    output: list[str] = []

    def take(count: int) -> int:
        nonlocal position
        if count < 0 or position + count > len(bits):
            raise PixCodeError("Segmento do QR Code truncado.")
        value = 0
        for bit in bits[position : position + count]:
            value = (value << 1) | bit
        position += count
        return value

    while position + 4 <= len(bits):
        mode = take(4)
        if mode == 0:
            break
        if mode == 1:
            count = take(10)
            text = []
            while count >= 3:
                value = take(10)
                if value > 999:
                    raise PixCodeError("Grupo numérico inválido no QR Code.")
                text.append(f"{value:03d}")
                count -= 3
            if count == 2:
                value = take(7)
                if value > 99:
                    raise PixCodeError("Grupo numérico inválido no QR Code.")
                text.append(f"{value:02d}")
            elif count == 1:
                value = take(4)
                if value > 9:
                    raise PixCodeError("Dígito inválido no QR Code.")
                text.append(str(value))
            output.append("".join(text))
        elif mode == 2:
            count = take(9)
            text = []
            while count >= 2:
                value = take(11)
                if value >= 45 * 45:
                    raise PixCodeError("Par alfanumérico inválido no QR Code.")
                text.append(ALPHANUMERIC[value // 45] + ALPHANUMERIC[value % 45])
                count -= 2
            if count == 1:
                value = take(6)
                if value >= 45:
                    raise PixCodeError("Caractere alfanumérico inválido no QR Code.")
                text.append(ALPHANUMERIC[value])
            output.append("".join(text))
        elif mode == 4:
            count = take(8)
            raw = bytes(take(8) for _ in range(count))
            try:
                output.append(raw.decode("utf-8"))
            except UnicodeDecodeError as error:
                raise PixCodeError("Segmento de texto inválido no QR Code.") from error
        else:
            raise PixCodeError(f"Modo {mode} não suportado no QR Code revisado.")
    return "".join(output)


def decode_qr_payload(png: bytes) -> str:
    """Return the exact text encoded in the reviewed QR version 8 PNG."""

    width, height, channels, rows = _read_png(png)
    minimum_x, maximum_x = width, -1
    minimum_y, maximum_y = height, -1
    for y, row in enumerate(rows):
        for x in range(width):
            if _is_dark(row, x, channels):
                minimum_x = min(minimum_x, x)
                maximum_x = max(maximum_x, x)
                minimum_y = min(minimum_y, y)
                maximum_y = max(maximum_y, y)
    if maximum_x < 0:
        raise PixCodeError("O QR Code não contém módulos escuros.")

    run = 0
    x = minimum_x
    while x <= maximum_x and _is_dark(rows[minimum_y], x, channels):
        run += 1
        x += 1
    if run == 0 or run % 7 != 0:
        raise PixCodeError("Não foi possível medir o módulo do QR Code.")
    module = run // 7
    code_width = maximum_x - minimum_x + 1
    code_height = maximum_y - minimum_y + 1
    if code_width % module != 0 or code_height % module != 0:
        raise PixCodeError("O QR Code não está alinhado em módulos inteiros.")
    if code_width // module != QR_SIZE or code_height // module != QR_SIZE:
        raise PixCodeError(
            f"O QR Code deve usar a versão {QR_VERSION} ({QR_SIZE}×{QR_SIZE} módulos)."
        )

    matrix = [
        [
            1
            if _is_dark(
                rows[minimum_y + row * module + module // 2],
                minimum_x + column * module + module // 2,
                channels,
            )
            else 0
            for column in range(QR_SIZE)
        ]
        for row in range(QR_SIZE)
    ]

    format_bits = _format_bits(matrix, QR_SIZE)
    format_data = (format_bits ^ 0x5412) >> 10
    if _bch_format(format_data) != format_bits:
        raise PixCodeError("Informação de formato do QR Code inválida.")
    error_level = (format_data >> 3) & 0x03
    mask = format_data & 0x07

    function = _function_mask(QR_SIZE)
    bits: list[int] = []
    column = QR_SIZE - 1
    upward = True
    while column > 0:
        if column == 6:
            column -= 1
        row_range = range(QR_SIZE - 1, -1, -1) if upward else range(QR_SIZE)
        for row in row_range:
            for current_column in (column, column - 1):
                if function[row][current_column]:
                    continue
                bit = matrix[row][current_column]
                if _mask_bit(mask, row, current_column):
                    bit ^= 1
                bits.append(bit)
        upward = not upward
        column -= 2

    codewords: list[int] = []
    for offset in range(0, len(bits) // 8 * 8, 8):
        value = 0
        for bit in bits[offset : offset + 8]:
            value = (value << 1) | bit
        codewords.append(value)

    block_lengths: list[int] = []
    for blocks, _total, data_words in BLOCKS[error_level]:
        block_lengths.extend([data_words] * blocks)
    blocks_data: list[list[int]] = [[] for _ in block_lengths]
    offset = 0
    for index in range(max(block_lengths)):
        for block, length in enumerate(block_lengths):
            if index < length:
                if offset >= len(codewords):
                    raise PixCodeError("QR Code truncado ao reconstruir os blocos.")
                blocks_data[block].append(codewords[offset])
                offset += 1
    data = bytes(value for block in blocks_data for value in block)
    return _parse_segments(data)
