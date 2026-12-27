import hashlib
from pathlib import Path
import tempfile
import unittest

from project_gate import sprite_request
from sprite_inspect import inspect
from test_studio import studio


class SpriteInspection(unittest.TestCase):
    def test_loop_preview(self):
        import struct
        import zlib
        from sprite_inspect import animated_preview, chunk, PNG_HEADER
        def pixel(value):
            data = zlib.compress(b'\0' + value)
            return (PNG_HEADER[:8] + chunk(b'IHDR', struct.pack('>IIBBBBB',1,1,8,6,0,0,0))
                    + chunk(b'IDAT', data[:3]) + chunk(b'IDAT', data[3:]) + chunk(b'IEND', b''))
        colors = [bytes([i,0,0,255]) for i in range(7)] + [bytes(4)]
        images = list(map(pixel, colors))
        result = animated_preview(images)
        pos, sequence, decoded = 8, [], []
        while pos < len(result):
            n, tag = struct.unpack_from('>I4s', result, pos)
            value = result[pos+8:pos+8+n]
            if tag == b'acTL':
                self.assertEqual(struct.unpack('>II', value), (8,0))
            if tag in (b'fcTL', b'fdAT'):
                sequence.append(int.from_bytes(value[:4], 'big'))
            if tag == b'fcTL':
                self.assertEqual(struct.unpack('>HHBB', value[-6:]), (1,6,0,0))
            if tag in (b'IDAT', b'fdAT'):
                decoded.append(zlib.decompress(value if tag == b'IDAT' else value[4:]))
            pos += 12 + n
        self.assertEqual(sequence, list(range(15)))
        self.assertEqual(decoded, [b'\0'+color for color in colors])
        for invalid in [images[:1], images+[images[0]], [images[0],studio.BLANK],
                        [images[0],images[1][:-1]+b'\0']]:
            with self.assertRaises(ValueError):
                animated_preview(invalid)

    def test_atomic_sequence(self):
        from sprite_inspect import publish_frames, directory_base
        from unittest.mock import patch
        import os
        frames = [('frame-00.png', b'first', ''), ('frame-01.png', b'second', '')]
        dest = self.root / 'sprite-test'
        def publish():
            publish_frames(self.root, directory_base(self.root), dest.name, frames,
                           self.path.name, studio.BLANK)
        original = os.open
        def fail_second(name, *args, **kwargs):
            if name == 'frame-01.png':
                self.assertFalse(dest.exists())
                raise OSError('write interrupted')
            return original(name, *args, **kwargs)
        with patch('os.open', fail_second), self.assertRaisesRegex(OSError, 'interrupted'):
            publish()
        self.assertEqual(list(self.root.iterdir()), [self.path])
        dest.mkdir()
        with self.assertRaises(FileExistsError):
            publish()
        self.assertEqual(list(dest.iterdir()), [])
        dest.rmdir()
        publish()
        self.assertEqual([p.read_bytes() for p in sorted(dest.iterdir())], [b'first', b'second'])
        self.assertFalse(list(self.root.glob('.sprite-pending-*')))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / 'private.png'
        self.path.write_bytes(studio.BLANK)
        self.request = dict(directory=str(self.root), file=self.path.name, objective='How large?',
                            model='gemini-4-hydrogen-medium')
        self.calls = []

    def studio(self, root, action, arguments):
        self.calls.append(action)
        self.assertEqual(action, 'sprite_inspect')
        self.assertEqual(arguments, {'path': 'source.png', 'component_limit': 1})
        self.assertEqual(list(root.iterdir()), [root / 'source.png'])
        data = (root / 'source.png').read_bytes()
        self.assertEqual(data, studio.BLANK)
        return dict(sha256=hashlib.sha256(data).hexdigest(), width=2, height=2, paletteSize=1,
                    opaquePixels=0, transparentPixels=4, partialAlphaPixels=0, path='source.png')

    def test_exact_summary_requires_separate_upload_approval(self):
        def worker(model, payload):
            self.assertEqual(model, self.request['model'])
            self.assertEqual(payload, dict(objective='How large?', sprite=dict(
                width=2, height=2, paletteSize=1, nontransparentPixels=0, transparentPixels=4,
                partialAlphaPixels=0)))
            return '2×2.'

        def approve(action, resource):
            self.calls.append(action)
            self.assertEqual(self.path.name in resource, action == 'sprite')
            return True

        self.assertEqual(sprite_request(self.request, worker, approve, self.studio), '2×2.')
        self.assertEqual(self.calls, ['sprite', 'sprite_inspect', 'delegate'])
        self.assertEqual(self.path.read_bytes(), studio.BLANK)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_exact_measurement_questions_return_locally_after_sprite_approval(self):
        cases = (
            ('How many transparent pixels?', 'Transparent pixels: 4'),
            ('What are the width and height?', 'Dimensions: 2 × 2'),
        )
        for objective, expected in cases:
            with self.subTest(objective=objective):
                self.calls.clear()
                approvals = []
                hosted = []
                request = {**self.request, 'objective': objective}

                def approve(action, resource):
                    approvals.append(action)
                    self.assertEqual(action, 'sprite')
                    return True

                def worker(*args):
                    hosted.append(args)
                    self.fail('Measurement-only request must not call the hosted worker')

                self.assertEqual(sprite_request(request, worker, approve, self.studio), expected)
                self.assertEqual(approvals, ['sprite'])
                self.assertEqual(self.calls, ['sprite_inspect'])
                self.assertEqual(hosted, [])
                self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_attachment_and_mixed_measurement_requests_do_not_take_local_shortcut(self):
        def forbidden(*args):
            self.fail('Attached request must be rejected before inspection or worker call')

        for field in ('files', 'attachments'):
            with self.subTest(attachment_field=field):
                attached = {**self.request, 'objective': 'How many transparent pixels?', field: ['image.png']}
                self.assertEqual(
                    sprite_request(attached, forbidden, forbidden, forbidden),
                    'Attach files to ordinary Antigravity messages only. No Google call.',
                )
        self.assertEqual(self.calls, [])

        request = {**self.request, 'objective': 'How many transparent pixels, and is the alpha edge smooth?'}
        approvals = []
        hosted = []

        def approve(action, resource):
            approvals.append(action)
            return True

        def worker(model, payload):
            hosted.append((model, payload))
            return 'interpretive answer'

        self.assertEqual(sprite_request(request, worker, approve, self.studio), 'interpretive answer')
        self.assertEqual(approvals, ['sprite', 'delegate'])
        self.assertEqual([action for action in self.calls if action == 'sprite_inspect'], ['sprite_inspect'])
        self.assertEqual(len(hosted), 1)
        self.assertEqual(hosted[0][1]['objective'], request['objective'])

    def test_measurement_inspection_decline_still_prevents_inspection(self):
        request = {**self.request, 'objective': 'What are the width and height?'}
        def forbidden(*args):
            self.fail('Declined local inspection must not proceed')

        self.assertEqual(
            sprite_request(request, forbidden, lambda *_: False, forbidden),
            'Sprite inspection declined. No Google call.',
        )
        self.assertEqual(self.calls, [])

    def test_animation_only_discloses_aggregate_after_two_decisions(self):
        other = self.root / "next.png"
        other.write_bytes(studio.BLANK)
        self.request["file"] += ", next.png"

        def validate(root, action, args):
            self.assertEqual(action, "sprite_validate_animation")
            self.assertEqual(args, {"frames": ["0.png", "1.png"]})
            rows = [dict(index=i, path=p, sha256=hashlib.sha256((root/p).read_bytes()).hexdigest())
                    for i, p in enumerate(args["frames"])]
            return dict(frames=rows, frameCount=2, valid=True, dimensions=dict(width=2, height=2),
                        paletteConsistent=True, uniqueOpaqueColors=0, anchorRule="bottom-center",
                        anchorDriftPixels=dict(xRange=0.5, yRange=1), note="private")

        def approve(action, preview):
            self.calls.append(action)
            self.assertEqual("next.png" in preview, action == "sprite")
            return True

        result = sprite_request(self.request, lambda _, data: data["sprite"], approve, validate)
        self.assertEqual(self.calls, ["sprite", "delegate"])
        self.assertEqual(result, dict(width=2, height=2, frameCount=2, paletteConsistent=True,
                                     uniqueOpaqueColors=0, bottomCenterDriftX=0.5, bottomCenterDriftY=1))
        def changed(*_):
            other.write_bytes(b"changed")
            return True

        with self.assertRaises(ValueError):
            inspect(self.root, self.request["file"], changed, self.fail)

    def test_deny_stale_and_symlink(self):
        def forbidden(*_):
            self.fail('Unexpected operation')

        self.assertIn('declined', sprite_request(self.request, forbidden, lambda *_: False, forbidden))
        self.assertIn('Upload declined', sprite_request(
            self.request, forbidden, lambda action, _: action == 'sprite', self.studio))
        link = self.root / 'link.png'
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            inspect(self.root, link.name, forbidden, forbidden)

        def change_after_preview(*_):
            self.path.write_bytes(studio.BLANK + b'changed')
            return True

        with self.assertRaises(ValueError):
            inspect(self.root, self.path.name, change_after_preview, forbidden)

class DrawTests(unittest.TestCase):
    def test_denial_and_changed_source(self):
        from sprite_inspect import draw
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / 'sample.png'
            source.write_bytes(studio.BLANK)
            self.assertIn('declined', draw(root, source.name, '0,0=#FF0000', lambda *_: False, self.fail))
            for invalid in ('2,0=#ffffff', '0,0=#ffffff 0,0=#000000', '0,0=#ff', '0,0=#abcdef |'):
                with self.assertRaises(ValueError):
                    draw(root, source.name, invalid, self.fail, self.fail)
            def changed(*args):
                source.write_bytes(b'changed')
                return True
            with self.assertRaises(ValueError):
                draw(root, source.name, '0,0=#ff0000', changed, self.fail)
            self.assertEqual(list(root.iterdir()), [source])
