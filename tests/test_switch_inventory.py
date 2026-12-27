"""Model preservation must apply equally to every existing provider."""
import unittest
from unittest.mock import patch

import switch


class InventoryPreservationTests(unittest.TestCase):
    def test_preserves_existing_models_and_checks_antigravity(self):
        before = {("other-provider", "example"): {"default"}}
        after = {**before, ("antigravity-acp", "family"): {"medium"}}
        with patch.object(switch, "inventory", return_value=after):
            switch.check_models([{"family": "family", "effort": "medium"}], before)

    def test_rejects_unexpected_non_antigravity_model(self):
        after = {("other-provider", "new"): {"default"}}
        with patch.object(switch, "inventory", return_value=after), patch.object(switch, "note"):
            with self.assertRaisesRegex(RuntimeError, "Original models changed"):
                switch.check_models([], {})

    def test_rejects_changed_existing_model(self):
        before = {("other-provider", "example"): {"default"}}
        after = {("other-provider", "example"): {"changed"}}
        with patch.object(switch, "inventory", return_value=after), patch.object(switch, "note"):
            with self.assertRaisesRegex(RuntimeError, "Original models changed"):
                switch.check_models([], before)
