"""Approval and result boundary for one project PNG inspection."""

import hashlib
import re
import struct
import tempfile
import zlib
from pathlib import Path

from project_handoff import check, directory_base, read_bytes


LIMIT = 512 * 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
SUMMARY = ("width", "height", "paletteSize", "opaquePixels", "transparentPixels", "partialAlphaPixels")


def frame(root, name):
    check(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. /-]{0,159}\.png", name, re.IGNORECASE))
    data = read_bytes(root, name, LIMIT)
    check(len(data) >= 33 and data.startswith(PNG_HEADER))
    width, height = struct.unpack_from(">II", data, 16)
    check(1 <= width <= 512 and 1 <= height <= 512)
    digest = hashlib.sha256(data).hexdigest()
    return data, width, height, digest


def animation(root, names, workspace, approve, call_studio):
    check(2 <= len(names) <= 8)
    frames = [frame(root, name) for name in names]
    _, width, height, _ = frames[0]
    check(all(item[1:3] == (width, height) for item in frames))
    preview = "\n".join(f"{root / n} · {f[3]}" for n, f in zip(names, frames))
    if not approve("sprite", "Sprite Studio · validate ordered frames locally, no writes to project\n"
                   + preview + "\nOnly aggregate dimensions, frame count, palette and anchor drift "
                   "can be shared after separate approval."):
        return None
    check(directory_base(root) == workspace)
    with tempfile.TemporaryDirectory(prefix="opencode-frames-") as staging:
        scratch = Path(staging)
        paths = [f"{i}.png" for i in range(len(names))]
        for name, item, path in zip(names, frames, paths):
            check(read_bytes(root, name, LIMIT) == item[0])
            (scratch / path).write_bytes(item[0])
        result = call_studio(scratch, "sprite_validate_animation", {"frames": paths})
        check(set(p.name for p in scratch.iterdir()) == set(paths))
        check(result["valid"] is True and result["dimensions"] == dict(width=width, height=height))
        check(result["frameCount"] == len(names) == len(result["frames"]))
        for i, (item, path, row) in enumerate(zip(frames, paths, result["frames"])):
            check(row["index"] == i and row["path"] == path and row["sha256"] == item[3])
            check(read_bytes(scratch, path, LIMIT) == item[0])
    colors, consistent = result["uniqueOpaqueColors"], result["paletteConsistent"]
    check(type(colors) is int and 0 <= colors <= width * height * len(names))
    check(type(consistent) is bool and result["anchorRule"] == "bottom-center")
    x, y = (result["anchorDriftPixels"][axis] for axis in ("xRange", "yRange"))
    for value, limit in ((x, width), (y, height)):
        check(type(value) in (int, float) and 0 <= value <= limit)
    return dict(width=width, height=height, frameCount=len(names), uniqueOpaqueColors=colors,
                paletteConsistent=consistent, bottomCenterDriftX=x, bottomCenterDriftY=y)


def inspect(root, name, approve, call_studio, *, reviewed=None):
    """Stage only the approved frames and return aggregate measurements."""
    check(root.is_absolute() and root.resolve() == root and root.is_dir())
    workspace = directory_base(root)
    if "," in name:
        check(reviewed is None)
        return animation(root, [n.strip() for n in name.split(",")], workspace, approve, call_studio)
    data, width, height, digest = frame(root, name)
    resource = (
        f"Sprite Studio · inspect one PNG, no project writes\n"
        f"Input: {root / name}\n"
        f"Source SHA-256 (local verification only): {digest}\n"
        "Measure width, height, palette size, and pixel transparency locally. "
        "Sharing any measurements with Antigravity requires separate approval. "
        "PNG bytes and paths stay on this Mac."
    )
    if reviewed is not None:
        check(reviewed == (workspace, name, digest))
    elif not approve("sprite", resource):
        return None
    check(directory_base(root) == workspace and read_bytes(root, name, LIMIT) == data)
    with tempfile.TemporaryDirectory(prefix="opencode-sprite-") as staging:
        scratch = Path(staging)
        source = scratch / "source.png"
        source.write_bytes(data)
        result = call_studio(scratch, "sprite_inspect", {"path": "source.png", "component_limit": 1})
        check(not source.is_symlink() and source.read_bytes() == data)
        check(list(scratch.iterdir()) == [source])
        check(isinstance(result, dict) and result.get("sha256") == digest and "error" not in result)
        summary = {key: result.get(key) for key in SUMMARY}
    pixels = width * height
    check(all(type(value) is int and 0 <= value <= pixels for value in summary.values()))
    check(summary["width"] == width and summary["height"] == height)
    check(summary["opaquePixels"] + summary["transparentPixels"] == pixels)
    check(summary["partialAlphaPixels"] <= summary["opaquePixels"] and summary["paletteSize"] > 0)
    summary["nontransparentPixels"] = summary.pop("opaquePixels")
    return summary


def chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def animated_preview(images):
    """Loop complete RGBA frames with source replacement, including transparent pixels."""
    check(2 <= len(images) <= 8)
    header = images[0][16:29]
    check(header[8:] == bytes([8, 6, 0, 0, 0]))
    width, height = struct.unpack('>II', header[:8])
    check(1 <= width <= 512 and 1 <= height <= 512)
    output = [PNG_HEADER[:8], chunk(b'IHDR', header), chunk(b'acTL', struct.pack('>II', len(images), 0))]
    seq = 0
    for index, image in enumerate(images):
        check(image.startswith(PNG_HEADER) and image[16:29] == header)
        pos, compressed = 8, []
        while pos < len(image):
            length, tag = struct.unpack_from('>I4s', image, pos)
            end = pos + 12 + length
            check(end <= len(image))
            check(zlib.crc32(image[pos+4:end-4]) == struct.unpack_from('>I', image, end-4)[0])
            if tag == b'IDAT':
                compressed.append(image[pos+8:end-4])
            elif tag == b'IEND':
                check(length == 0 and end == len(image))
                break
            else:
                check((tag == b'IHDR' and pos == 8) or tag in (b'PLTE', b'pHYs', b'sRGB', b'gAMA', b'cHRM')
                      or (tag[0] & 32 and tag not in (b'acTL', b'fcTL', b'fdAT')))
            pos = end
        else:
            raise ValueError('Missing PNG end')
        data = b''.join(compressed)
        decoder = zlib.decompressobj()
        stride = 4 * width + 1
        rows = decoder.decompress(data, stride * height + 1)
        check(decoder.eof and not decoder.unused_data and len(rows) == stride * height)
        check(all(f <= 4 for f in rows[::stride]))
        output.append(chunk(b'fcTL', struct.pack('>IIIIIHHBB', seq, width, height, 0, 0, 1, 6, 0, 0)))
        seq += 1
        if index:
            output.append(chunk(b'fdAT', struct.pack('>I', seq) + data))
            seq += 1
        else:
            output.append(chunk(b'IDAT', data))
    return b''.join(output) + chunk(b'IEND', b'')


def draw(root, source, specification, approve, call_studio, expected=None):
    """Render one new candidate per frame, never replace a project file."""
    import secrets
    check(root.is_absolute() and root.resolve() == root)
    identity = directory_base(root)
    if source == 'blank':
        width = height = 16
        raw = PNG_HEADER[:8] + chunk(b'IHDR', struct.pack('>IIBBBBB', 16, 16, 8, 6, 0, 0, 0))
        raw += chunk(b'IDAT', zlib.compress(bytes(16 * 65))) + chunk(b'IEND', b'')
        digest = hashlib.sha256(raw).hexdigest()
    else:
        raw, width, height, digest = frame(root, source)
    check(expected is None or expected == digest)
    frames = []
    for line in specification.split('|'):
        edits = []
        seen = set()
        for pixel in line.split():
            match = re.fullmatch(r'(\d{1,3}),(\d{1,3})=#([0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)', pixel)
            check(match)
            x, y = map(int, match.groups()[:2])
            check(x < width and y < height and (x, y) not in seen)
            seen.add((x, y))
            rgba = list(bytes.fromhex(match[3]))
            edits.append(dict(x=x, y=y, rgba=rgba if len(rgba) == 4 else rgba + [255]))
        check(1 <= len(edits) <= 32)
        frames.append(edits)
    check(1 <= len(frames) <= 8)
    folder = 'sprite-' + secrets.token_hex(6)
    extra = ' and a looping preview.apng (6 fps)' if len(frames) > 1 else ''
    if not approve('sprite', f'Local Sprite Studio · {source} · {digest}\n{specification}\n'
                   f'Create {len(frames)} new PNG frame(s){extra} in {root / folder}. No Google call.'):
        return 'Sprite creation declined.'
    check(directory_base(root) == identity)
    if source != 'blank':
        check(frame(root, source)[0] == raw)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        (scratch/'source.png').write_bytes(raw)
        for index, edits in enumerate(frames):
            name = f'frame-{index:02}.png'
            result = call_studio(scratch, 'sprite_apply_pixel_edits',
                                 dict(source='source.png', output=name, edits=edits))
            data, w, h, sha = frame(scratch, name)
            check((w, h) == (width, height) and result['candidateSha256'] == sha)
            check(result['stagedOnly'] is True and 0 < result['changedPixelCount'] <= len(edits))
            check(frame(scratch, 'source.png')[0] == raw)
            results.append((name, data, sha))
    if len(results) > 1:
        preview = animated_preview([data for _, data, _ in results])
        results.append(('preview.apng', preview, hashlib.sha256(preview).hexdigest()))
    publish_frames(root, identity, folder, results, source, raw)
    return '\n'.join(f'{folder}/{name} · {sha}' for name, _, sha in results)


def publish_frames(root, identity, folder, results, source, raw):
    """Publish the whole sequence at once; never replace an existing directory."""
    import ctypes
    import os
    import secrets
    rename = ctypes.CDLL(None, use_errno=True).renameatx_np
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    pending = '.sprite-pending-' + secrets.token_hex(12)
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        check(identity == f'directory:{st.st_dev}:{st.st_ino}')
        os.mkdir(pending, mode=0o700, dir_fd=fd)
        try:
            target = os.open(pending, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except OSError:
            os.rmdir(pending, dir_fd=fd)
            raise
        created = []
        try:
            for name, data, sha in results:
                out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target)
                with os.fdopen(out, 'wb') as f:
                    created.append(name)
                    f.write(data)
            check(directory_base(root) == identity)
            if source != 'blank':
                check(frame(root, source)[0] == raw)
            check(os.path.samestat(os.fstat(target), os.stat(pending, dir_fd=fd, follow_symlinks=False)))
            # Darwin RENAME_EXCL also rejects an existing empty destination.
            if rename(fd, os.fsencode(pending), fd, os.fsencode(folder), 0x4):
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error))
        except BaseException:
            for name in created:
                os.unlink(name, dir_fd=target)
            os.rmdir(pending, dir_fd=fd)
            raise
        finally:
            os.close(target)
    finally:
        os.close(fd)
