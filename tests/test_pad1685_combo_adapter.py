"""PAD-1685: a user asked to use one Wi-Fi + Bluetooth combo stick on a Spike 2 machine.

The Bluetooth plugin's Spike 2 btusb.ko has no Realtek set-up and PAD's Wi-Fi drivers are all Realtek, so no combo
stick gets both halves working; every place that tells the user which adapter to buy says so, and points at a hub.
"""
import json

from pinball_decryptor.core import bluetooth_card, wifi_card
from pinball_decryptor.webui import help_content
from pinball_decryptor.webui.tabs import plugins

COMBO = 'Wi-Fi and Bluetooth in one cannot do both'


def test_wifi_adapter_note_says_combo_sticks_cannot_do_both():
    assert COMBO in wifi_card.ADAPTER_NOTE and 'small powered USB hub' in wifi_card.ADAPTER_NOTE
    assert wifi_card.ADAPTER_NOTE.startswith('These are the three kinds of USB Wi-Fi adapter')


def test_bluetooth_what_it_needs_row_spike2_only():
    needs = dict((r[0], r[1]) for r in bluetooth_card.details(bluetooth_card.SPIKE2))['What it needs']
    assert COMBO in needs and 'USB hub' in needs and 'StarTech' in needs
    s3 = json.dumps(bluetooth_card.details(bluetooth_card.SPIKE3))
    assert COMBO not in s3                      # Spike 3 uses the machine's own radio


def test_plugin_guide_and_help_say_it_too():
    assert COMBO in json.dumps(plugins.BLUETOOTH_GUIDE, default=str)
    assert COMBO in json.dumps(help_content.HELP_CONTENT, default=str)
