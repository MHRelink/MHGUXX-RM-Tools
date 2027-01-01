"""Read-only MH4G JP 1.2 Gravios command and GU projectile audits."""
import hashlib
import struct

JP12 = "eb2b6b9c4bc10d2c9ea5b00d05e87a6a5bbad4768298b17c6d24e8f50f6283d5"


def motions(word, start, end, lower, upper):
    """Collect only opcode zero references within this actor's descriptor pool."""
    result = {}
    for pc in range(start, end, 8):
        if word(pc) != 0:
            continue
        ptr = word(pc + 4)
        if ptr % 4 or not lower <= ptr <= upper - 4:
            raise ValueError(f"invalid motion descriptor at {pc:#x}")
        value = word(ptr)
        result[pc] = f"{value >> 8}/{value & 255}"
    return result


def audit(code):
    if hashlib.sha256(code).hexdigest() != JP12:
        return {"status": "unknown executable"}

    def word(addr):
        return struct.unpack_from("<I", code, addr - 0x100000)[0]

    refs = motions(word, 0xfc7384, 0xfc798c, 0xfc798c, 0xfc833c)
    # Group 10 at 0x7f07f0. Use literal slots, excluding adjacent actors.
    routes = {}
    for key, literal in (("10/148", 0x7f0f20), ("10/161 +78bf=0", 0x7f0edc),
                         ("10/161 +78bf!=0", 0x7f0ed8), ("10/155", 0x7f0ed0),
                         ("10/187", 0x7f0f08), ("10/188", 0x7f0f0c)):
        start = word(literal)
        seq = []
        for pc in range(start, 0xfc798c, 8):
            if word(pc) in (0xfe, 0xff):
                break
            if pc in refs:
                seq.append(refs[pc])
        else:
            raise ValueError(f"unterminated Gravios command {key}")
        routes[key] = seq
    path = word(word(word(0xbed590) + 50 * 4) + 2 * 4) - 0x100000
    return {"status": "JP 1.2 direct motion commands only", "references": len(refs),
            "3/24": [hex(pc) for pc, value in refs.items() if value == "3/24"],
            "routes": routes,
            "projectiles": {"frame": struct.unpack_from("<f", code, 0x7ef11c - 0x100000)[0],
                            "effects": shell_effects(code, word)},
            "beam": {"motion": word(0x7eecb0), "frame": struct.unpack("<f", struct.pack("<I", word(0x7eecc8)))[0],
                     "selector": word(0x7eeb8c) & 255,
                     "path": code[path:code.index(b"\0", path)].decode("ascii")}}


def shell_effects(code, word):
    """JP 1.2 shell class 12, actor byte +0xfd. Effect index is not the path suffix."""
    table = word(0xc46270)
    families = word(0xbed590)
    rows = []
    for instruction in (0x7ef000, 0x7ef058, 0x7ef054):
        shell = word(instruction) & 255
        at = table + shell * 8
        family, effect = struct.unpack_from("<BB", code, at - 0x100000)
        path = word(word(families + family * 4) + effect * 4) - 0x100000
        rows.append(dict(shell=shell, family=family, index=effect, mask=word(at + 4),
                         path=code[path:code.index(b"\0", path)].decode("ascii")))
    return rows


def model_layers(data):
    """Return mesh dependencies by emitter, independent of renderer visibility."""
    if len(data) < 48 or data[:4] != b"EFL\0":
        raise ValueError("invalid effect header")
    count = struct.unpack_from("<H", data, 16)[0]
    if 48 + 16 * count > len(data):
        raise ValueError("truncated emitter table")
    result = []
    for i in range(count):
        a, b = struct.unpack_from("<II", data, 48 + i * 16)
        if b & 255 != 5:
            continue
        channel = 48 + (a >> 8)
        model = 48 + (b >> 8)
        if channel + 4 > len(data) or model + 260 > len(data):
            raise ValueError("truncated model emitter")
        name = data[model+80:model+144].split(b"\0")[0].decode("ascii")
        result.append(dict(emitter=i, mask=struct.unpack_from("<I", data, channel)[0],
                           model=name, group=struct.unpack_from("<I", data, model+256)[0] >> 12))
    return result


def select_emitters(data, indices):
    """Lab only. Compact the references, leaving shared masks and data in place."""
    if len(data) < 48 or data[:8] != bytes.fromhex("45464c0006031220"):
        raise ValueError("expected GU EFL")
    count, joints = struct.unpack_from("<HH", data, 16)
    end = 48 + count * 16
    if end + joints * 4 > len(data) or not indices or len(set(indices)) != len(indices):
        raise ValueError("invalid emitter selection or truncated table")
    if any(i < 0 or i >= count for i in indices):
        raise ValueError("invalid emitter index")
    out = bytearray(data)
    struct.pack_into("<H", out, 16, len(indices))
    rows = b"".join(data[48+i*16:64+i*16] for i in indices)
    rows += data[end:end+joints*4]
    out[48:48+len(rows)] = rows
    return bytes(out)


SHELL = r"shell\em\em005_00_shell13\em005_00_13"
PRIVATE_SHELL = r"shell\em\em005_01_shell13\em005_01_13"
# GU 1.4.0 em005_00.arc, decompressed shell 13 XFS (not the same-name FUP).
STOCK_SHELL_SHA256 = "e6f03cf61e38e0b62136e9c504d7b370554f77f6fe837cb02b5f653b555d671a"
PARAMS = tuple(SHELL + f"_ef{i:03}" for i in range(3))
ALT = PRIVATE_SHELL + "_ef002"
STOCK = r"effect\pel\em\em005_00u"
PRIVATE = r"effect\pel\em\em005_01u"
BEAM = r"effect\em\em005\em005_01_803"
SECOND = r"effect\em\em005\em005_01_806"
MESH = r"effect\base\em005_01_804"
TEXTURE = r"effect\base\em005_01_805_NOMIP"
MRL = 0x2749c8a8


def beam_members():
    # The shell XFS shares its ARC path with a FUP. Kind is part of the key.
    kinds = {
        0x4aa69872: (SHELL, PRIVATE_SHELL), 0x1eb12c38: (*PARAMS, ALT),
        0x5a525c16: (STOCK, PRIVATE), 0x6d5ae854: (BEAM, SECOND),
        0x58a15856: (MESH,), MRL: (MESH,), 0x241f5deb: (TEXTURE,),
    }
    return {(name, kind): None for kind, names in kinds.items() for name in names}


def projectile_rows(pel):
    """Read GU v15 group 2. Each row has two counted strings and 160 fixed bytes."""
    if pel[:8] != b"PEL\0\x0f\0\0\0":
        raise ValueError("expected GU PEL v15")
    offset = 8
    result = []
    for group in range(3):
        if offset + 4 > len(pel):
            raise ValueError(f"missing PEL group {group}")
        count, = struct.unpack_from("<I", pel, offset)
        offset += 4
        for _ in range(count):
            start = offset + 1
            if offset >= len(pel) or start + pel[offset] >= len(pel):
                raise ValueError(f"truncated PEL path in group {group}")
            offset = start + pel[offset]
            path = pel[start:offset].decode("ascii")
            offset += 1 + pel[offset]
            if offset + 160 > len(pel):
                raise ValueError(f"truncated PEL row in group {group}")
            uid, = struct.unpack_from("<H", pel, offset + 48)
            if group == 2:
                result.append((uid, path))
            elif path in (BEAM, SECOND):
                raise ValueError(f"private projectile in PEL group {group} at {uid}")
            offset += 160
    if offset != len(pel):
        raise ValueError("unexpected trailing PEL data")
    return result


def check_body(layers, members, problems):
    """Check both beam passes; flare and impact layers can still be GU assets."""
    body = [layer for layer in layers if layer["emitter"] in (4, 9)]
    if len(body) != 2 or any(x["model"] != MESH or x["group"] or not x["mask"] for x in body):
        problems.append("unexpected Gravios projectile body binding")
    for name, tag in ((MESH, "MOD"), (MESH, "MRL"), (TEXTURE, "TEX")):
        if tag not in members.get(name, ()):
            problems.append(f"missing Gravios projectile {tag}: {name}")
    return body


def check_shell_roots(files, dual, problems):
    """v0.9 redirected the shared root. v1 keeps stock bytes and adds a private XFS."""
    roots = [(SHELL, PARAMS[2], STOCK if dual else PRIVATE)]
    if dual:
        roots.append((PRIVATE_SHELL, ALT, PRIVATE))
    for path, param, pel in roots:
        shell = files.get(path) or b""
        if len(shell) != 2226 or not shell.startswith(b"XFS\0\x10\0\x01\0"):
            problems.append(f"{path}: expected GU shell 13 XFS")
            continue
        # Both roots keep the sound, first body and trailing stock FUP reference.
        for offset, name in ((960, PARAMS[0]), (1234, PARAMS[1]), (1508, param),
                             (1765, pel), (2188, SHELL)):
            if not shell.startswith(name.encode() + b"\0", offset):
                problems.append(f"{path}: shell 13 reference at {offset} must select {name}")
    if dual:
        public = files.get(SHELL) or b""
        if hashlib.sha256(public).hexdigest() != STOCK_SHELL_SHA256:
            problems.append(f"{SHELL}: shared shell 13 must match the original GU 1.4.0 XFS")
        # Restrict the private changes to two fixed-width fields. In particular,
        # a blanket 00->01 rename would also redirect sound and hit references.
        expected = bytearray(public)
        for offset, name in ((1508, ALT), (1765, PRIVATE)):
            expected[offset:offset + len(name)] = name.encode()
        if files.get(PRIVATE_SHELL) != expected:
            problems.append(f"{PRIVATE_SHELL}: expected only private ef002 and PEL changes")


def check_projectiles(payloads, members, bindings, version, report):
    """Verify the private shell 13 dependency chain without loading port code."""
    from .deps import parse_version
    # The mesh and its material are distinct members under the same name.
    files = {name: data for (name, kind), data in payloads.items() if kind != MRL}
    parsed = parse_version(version)
    extensions = (PRIVATE_SHELL, ALT, SECOND)
    dual = bool(parsed and parsed.major) or any(name in members for name in extensions)
    if not dual and BEAM not in members and parsed and parsed.minor < 8:
        return
    problems = report["problems"]
    previous = len(problems)
    if bindings.get(17) != PRIVATE:
        problems.append(f"expected Gravios slot 17 to select {PRIVATE}")
    for name, data in files.items():
        if data is None and (dual or name not in extensions):
            problems.append(f"missing or mistyped Gravios projectile member: {name}")

    check_shell_roots(files, dual, problems)
    xfs = b"XFS\0\x10\0\x01\0"
    controls = [(PARAMS[0], (999, 1, 0xffffffff)), (PARAMS[1], (0, 1, 150)),
                (PARAMS[2], (0, 1, 150))]
    if dual:
        controls.append((ALT, (0, 1, 151)))
    for name, expected in controls:
        data = files[name] or b""
        if data and (len(data) != 417 or not data.startswith(xfs)
                     or struct.unpack_from("<3I", data, -12) != expected):
            problems.append(f"{name}: expected shell 13 control {expected}")

    expected = [(150, BEAM)]
    if dual:
        expected.append((151, SECOND))
    for name, wanted in ((STOCK, [(150, r"effect\em\em005\em005_00_000")]), (PRIVATE, expected)):
        if files[name]:
            try:
                rows = projectile_rows(files[name])
            except ValueError as exc:
                problems.append(f"{name}: {exc}")
                continue
            actual = [(i, path) for i, path in rows if i in (150, 151) or path in (BEAM, SECOND)]
            if sorted(actual) != wanted:
                problems.append(f"{name}: expected PEL group 2 {wanted}, got {actual}")

    mrl = payloads[MESH, MRL] or b""
    if mrl[:8] != b"MRL\0\x22\0\0\0" or not mrl.startswith(TEXTURE.encode() + b"\0", 40):
        problems.append(f"{MESH}: expected MRL texture {TEXTURE}")
    for name, magic in ((MESH, b"MOD\0"), (TEXTURE, b"TEX\0")):
        if files[name] and not files[name].startswith(magic):
            problems.append(f"{name}: wrong projectile resource type")
    branches = {}
    for uid, name in expected:
        efl = files[name]
        if not efl:
            continue
        if (len(efl) < 48 or efl[:8] != b"EFL\0\x06\x03\x12\x20"
                or struct.unpack_from("<I", efl, 8)[0] != len(efl) - 48):
            problems.append(f"{name}: invalid GU EFL")
            continue
        errors = []
        body = check_body(model_layers(efl), members, errors)
        problems.extend(f"{name}: {error}" for error in errors)
        if uid == 150:
            report["beam_models"] = body
        if len(body) == 2:
            model = 48 + (struct.unpack_from("<I", efl, 52 + 16*9)[0] >> 8)
            alpha = [efl[model + 75], efl[model + 79]]
            if alpha != ([40, 40] if uid == 150 else [30, 30]):
                problems.append(f"{name}: unexpected emitter 9 alpha {alpha} for PEL {uid}")
            branches["ef001" if uid == 150 else "ef002"] = dict(
                parameter=PARAMS[1] if uid == 150 else ALT, pel=uid, effect=name,
                emitter9_alpha=alpha, models=body)
    if len(problems) == previous:
        report["beam_root"] = PRIVATE_SHELL if dual else SHELL
        report["beam_branches"] = branches
