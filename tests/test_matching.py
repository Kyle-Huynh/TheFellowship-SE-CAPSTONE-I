"""Matcher coverage: the real-world labeled dataset, PC edge cases, and generic rules.

Coverage for the built-in PC matcher and the config-driven generic matcher.
"""

import json

import pytest

from scraper.config import repo_root
from scraper.matching import (
    canonical_item_identity,
    is_for_parts_listing,
    is_gpu_accessory_listing,
    is_whole_system_listing,
    item_condition,
    match_generic_title,
    match_pc_title,
    match_title,
)

REAL_WORLD = repo_root() / "tests" / "fixtures" / "matching-real-world.json"
AIRPLANE_RULES = {
    "categories": {
        "Airplane": {
            "includeAny": ["cessna 172", "piper pa-28"],
            "includeAll": [],
            "excludeAny": ["for parts", "rc plane", "model kit"],
            "units": {"pattern": r"(\d{2,4})\s*hp", "label": "hp"},
        }
    }
}


def real_world_cases():
    cases = json.loads(REAL_WORLD.read_text(encoding="utf-8"))
    assert cases
    return cases


def test_configured_item_identifier_normalizes_model_spacing():
    rules = [
        {
            "category": "CPU",
            "id": "ryzen-7-5800x3d",
            "name": "Ryzen 7 5800X3D",
            "aliases": ["5800 x3d", "100-100000651", "100-000000651"],
        }
    ]

    assert canonical_item_identity("AMD Ryzen 7 5800 X3D 8-Core", "CPU", rules) == (
        "ryzen-7-5800x3d",
        "Ryzen 7 5800X3D",
    )
    assert canonical_item_identity("AMD Ryzen 7 5800X3D CPU 100-100000651WOF", "CPU", rules)[0] == "ryzen-7-5800x3d"


@pytest.mark.parametrize("case", real_world_cases(), ids=lambda case: case["id"])
def test_real_world_matching_dataset(case):
    """Every labeled live listing is classified according to the matcher contract."""
    result = match_pc_title(case["title"])
    if case["expectedCategory"] is None:
        assert result is None, f"{case['id']}: {case['reason']}"
    else:
        assert result is not None, f"{case['id']}: {case['reason']}"
        assert result.category == case["expectedCategory"], f"{case['id']}: {case['reason']}"


def test_matches_a_1200w_psu_with_units():
    result = match_pc_title("[PSU] Corsair RM1200x 1200W 80+ Gold $189.99 @ Newegg")
    assert (result.category, result.units, result.unit_label) == ("PSU", 1200, "watt")


def test_matches_hyphenated_wattage():
    assert match_pc_title("[PSU] 1200-Watt Gold PSU $180").category == "PSU"


def test_does_not_match_a_lower_wattage_psu():
    assert match_pc_title("[PSU] Corsair RM850x 850W $120 @ Newegg") is None


def test_matches_32gb_ddr4_ram_with_units():
    result = match_pc_title("[RAM] Corsair Vengeance 32GB (2x16GB) DDR4-3200 $80")
    assert (result.category, result.units, result.unit_label) == ("RAM", 32, "GB")


def test_matches_ddr4_ram_above_32gb():
    assert match_pc_title("[RAM] Kingston FURY 64GB DDR4-3600 Kit $150").units == 64


def test_does_not_match_ddr4_ram_under_32gb():
    assert match_pc_title("[RAM] 16GB DDR4-3200 $40") is None


def test_does_not_match_ddr5_ram():
    assert match_pc_title("[RAM] 32GB DDR5-6000 $140") is None


@pytest.mark.parametrize(
    "title",
    [
        "GIGASTONE DDR4 RAM White RGB Game Turbo Desktop RAM 32GB (2x16GB) DDR4-3200MHz UDIMM",
        "PUSKILL 32GB Kit (2x16GB) DDR4 RAM 3200MHz Desktop Memory",
    ],
)
def test_rejects_ram_from_brands_outside_the_allowlist(title):
    assert match_pc_title(title) is None


@pytest.mark.parametrize(
    "title",
    [
        "CORSAIR Vengeance 32GB DDR4 Desktop Memory",
        "G.SKILL Ripjaws V 32GB DDR4 Desktop Memory",
        "Kingston FURY Beast 32GB DDR4 Desktop Memory",
        "Crucial Pro 32GB DDR4 Desktop Memory",
        "TEAMGROUP Elite 32GB DDR4 Desktop Memory",
        "T-FORCE Vulcan Z 32GB DDR4 Desktop Memory",
    ],
)
def test_accepts_every_approved_ram_brand_and_alias(title):
    assert match_pc_title(title).category == "RAM"


@pytest.mark.parametrize(
    "title",
    [
        "A-Tech 32GB (2x16GB) DDR4 2400 MHz SODIMM PC4-19200 CL17 2Rx8 Non-ECC Laptop RAM Memory Modules",
        "Generic 32GB DDR4 3200MHz SODIMM CL22 260-Pin Memory Module",
        "PNY 32GB DDR4 2666MHz Laptop Memory, compatible with Intel Core i9 and AMD Ryzen 9 based systems, CL19 UDIMM",
    ],
)
def test_does_not_match_laptop_or_sodimm_ram(title):
    assert match_pc_title(title) is None


@pytest.mark.parametrize(
    "title",
    [
        'MSI Katana Gaming Laptop RAM 32GB DDR4 RTX 5070 Ti 15.6" 144Hz',
        'ASUS ROG Strix G16 Gaming Laptop RAM 32GB DDR4 Intel Core i9 RTX 5070 Ti 1TB SSD 16" 240Hz',
        "Lenovo Legion Pro 7i Gaming Laptop Memory 32GB DDR4 RTX 5070 Ti 1TB SSD",
        "Alienware m18 Gaming Laptop RAM: 32GB DDR4, GPU: RTX 5070 Ti, Storage: 1TB",
        "Gaming Laptop RAM 32GB DDR4 great for Core i9 gamers 1TB SSD Windows 11",
        "Acer Predator Gaming Laptop RAM 32GB DDR4 perfect for Ryzen 9 gaming 1TB SSD Windows 11",
        "HP Omen Gaming Laptop RAM 32GB DDR4 ideal for Core i7 users 512GB SSD",
        "Lenovo Legion Gaming Laptop RAM 32GB DDR4 built for Ryzen 7 speed 1TB SSD Win11",
        "Razer Blade 16 Gaming Laptop RAM 32GB DDR4, one of the best gaming systems available, Intel Core i9 processor, RTX 5070 Ti, 1TB SSD",
    ],
)
def test_rejects_whole_laptop_systems_that_merely_spec_ram(title):
    assert match_pc_title(title) is None


@pytest.mark.parametrize(
    "title",
    [
        "Crucial 32GB DDR4 3200MHz Desktop RAM, for Desktop PC upgrade, CL22 UDIMM",
        "Corsair Vengeance 32GB DDR4 for Gaming Desktop Memory",
    ],
)
def test_keeps_ram_marketed_for_desktops_by_compatibility_phrase(title):
    assert match_pc_title(title).category == "RAM"


@pytest.mark.parametrize(
    "title",
    [
        "GIGABYTE AORUS PRIME 5 Gaming Desktop PC, AMD Ryzen 7 9700X, GIGABYTE RTX 5060 Ti, 32GB DDR5, 2TB SSD, Windows 11, Black",
        "Hoengager AI Gaming PC -AMD Ryzen 7 7800X3D 8-Core 4.2 GHz- GeForce RTX 5060 Ti 16G DLSS 4- 32GB DDR5 6000MHz - 1TB PCIe SSD- Prebuilt PC 850W PSU,240 AIO Liquid cooler, Windows 11 Desktop-Black",
        'Thunderobot Zero 16 Pro 5060 Ti Gaming Laptop, 16" QHD+ 360Hz Hummingbird Display, Core Ultra 9 275HX, GeForce RTX 5060 Ti, 32GB DDR5, 1TB SSD',
        'ASUS ROG Zephyrus Duo 16" Gaming Laptop - Intel Core Ultra 9 386H - NVIDIA GeForce RTX 5060Ti - 32GB LPDDR5X - 1TB M.2 SSD - Windows 11 Home',
        "ArsenalPC ASUS Prime AP202 - AMD Ryzen 7-9800X3D 16 core 4.7GHz - GeForce RTX 5060 Ti - 2TB NVMe SSD - 32GB DDR5 - 850W - Windows 11 Liquid Cooled GamingPC",
        "CyberPowerPC Gaming-PC Desktop, AMD Ryzen 7 7700X, GeForce RTX 5060 Ti, 32GB DDR5, 1TB SSD, Windows 11",
    ],
)
def test_rejects_whole_systems_that_spec_a_5060_ti(title):
    assert match_pc_title(title) is None


@pytest.mark.parametrize(
    "title",
    [
        "[GPU] ASUS RTX 5060 Ti 16GB $750 @ Amazon",
        "MSI 5060Ti Gaming X 16GB $770",
        "ASUS rtx5060ti OC 16GB $780",
        "ASUS TUF Gaming GeForce RTX 5060 Ti OC Edition 16GB GDDR7 TUF-RTX5060TI-O16G-GAMING PCI-Express 5.0 DLSS 4.0 Graphics Card",
        "ASUS TUF Gaming white GeForce RTX 5060 Ti OC Edition 16GB GDDR7 TUF-RTX5060TI-O16G-WHITE-GAMING PCI-Express 5.0 DLSS 4.0 Graphics Card",
        "Refurbished PNY ARGB GeForce RTX 5060 Ti 16GB GDDR7 DLSS 4.0 PCI Express 5.0 x16 ATX Graphics Card RTX5060 Ti ARGB EPIC-X RGB Triple Fan GPU",
        "Used - Good ASUS PRIME GeForce RTX 5060 Ti 16GB 256-Bit GDDR7 PCI Express 5.0 DLSS 4.0 Graphics Card PRIME-RTX5060TI-16G",
    ],
)
def test_matches_standalone_16gb_5060_ti_cards(title):
    assert match_pc_title(title).category == "GPU"


def test_does_not_match_the_8gb_vram_variant():
    title = "MSI Ventus GeForce RTX 5060 Ti 8GB GDDR7 PCI Express 5.0 x 16 (use x8) ATX Graphics Card RTX 5060 Ti 8G VENTUS 2X OC PLUS"
    assert match_pc_title(title) is None


def test_does_not_match_a_longer_number_containing_5060():
    assert match_pc_title("[GPU] Some 45060ti Fake Card $500") is None


def test_does_not_match_a_non_ti_card():
    assert match_pc_title("[GPU] RTX 5060 (non-Ti) $550") is None


def test_does_not_match_an_unrelated_item():
    assert match_pc_title("[Mouse] Logitech G502 $40") is None


def test_matches_a_standalone_5800x3d_cpu():
    assert match_pc_title("AMD Ryzen 7 5800X3D 8-Core, 16-Thread Desktop Processor $279").category == "CPU"
    assert match_pc_title("AMD Ryzen 7 5800 X3D Desktop Processor $279").category == "CPU"


def test_does_not_match_an_unrelated_cpu():
    assert match_pc_title("AMD Ryzen 7 5800X Desktop Processor $180") is None


def test_does_not_match_a_cooler_claiming_5800x3d_compatibility():
    title = "Cooler Master Hyper 212 Halo Black CPU Air Cooler, compatible with AMD Ryzen 5800X3D/AM4 sockets $45"
    assert match_pc_title(title) is None


@pytest.mark.parametrize(
    "title",
    [
        "ASUS ROG Strix B550-F Gaming AM4 ATX Motherboard $160",
        "MSI MPG X570 Gaming Plus AM4 ATX Motherboard $180",
        "Gigabyte X570S Aorus Elite AM4 ATX Motherboard $190",
        "GIGABYTE B550 Eagle WIFI6 AMD ATX Motherboard, Supports Ryzen 5000/4000/3000 Processors, DDR4, 10+3 Power Phase",
    ],
)
def test_matches_am4_b550_x570_motherboards(title):
    assert match_pc_title(title).category == "Motherboard"


def test_does_not_match_older_or_non_am4_chipsets():
    assert match_pc_title("ASRock B450M Pro4 AM4 mATX Motherboard $80") is None
    assert match_pc_title("ASUS ROG Strix B560-F Gaming LGA1700 ATX Motherboard $150") is None


def test_does_not_match_a_cooler_claiming_motherboard_compatibility():
    assert match_pc_title("Noctua NH-D15 CPU Air Cooler, compatible with AM4 B550/X570 motherboards $110") is None


@pytest.mark.parametrize(
    "title",
    [
        "Micro Center Combo: AMD Ryzen 7 5800X3D 8-Core CPU + MSI B550 Gaming Plus AM4 Motherboard Bundle $249.99",
        "AMD Ryzen 7 5800X3D + ASUS TUF Gaming B550-Plus AM4 Motherboard + 32GB DDR4 RAM Combo Kit $389.99",
        "AMD Ryzen 7 5800X3D CPU bundled with ASRock X570 AM4 Motherboard $299.99",
        "NEWEGG Motherboard CPU Memory Combo-B550 Eagle WIFI6 Motherboard Bundle with Ryzen 7 5800X3D 8-Core 3.4 GHz CPU and T-Force Delta RGB 16GB (2 x 8GB) 288-Pin PC RAM DDR4 3200 Desktop Memory",
    ],
)
def test_bundle_wins_over_the_single_part_branches(title):
    assert match_pc_title(title).category == "Bundle"


def test_cpu_only_and_motherboard_only_listings_keep_their_own_category():
    assert match_pc_title("AMD Ryzen 7 5800X3D 8-Core, 16-Thread Desktop Processor $279").category == "CPU"
    assert match_pc_title("ASUS ROG Strix B550-F Gaming AM4 ATX Motherboard $160").category == "Motherboard"


def test_whole_system_helper_rejects_prebuilts_and_workstations():
    assert is_whole_system_listing("Dell Precision 7960 Workstation Tower, 128GB RAM, 1200W PSU") is True
    assert is_whole_system_listing("ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card") is False


def test_gpu_accessory_helper_rejects_power_adapters():
    assert is_gpu_accessory_listing("PCIe 5.1 12V-2x6 GPU Adapter, 600W Power Connector for RTX cards") is True
    assert is_gpu_accessory_listing("ASUS PRIME GeForce RTX 5060 Ti 16GB Graphics Card") is False


# --- Generic (config-driven) matcher ---------------------------------------


def test_generic_matches_either_include_any_entry():
    assert match_generic_title("1976 Cessna 172M, 180HP, low time", AIRPLANE_RULES).category == "Airplane"
    assert match_generic_title("Piper PA-28-161 Warrior II for sale", AIRPLANE_RULES).category == "Airplane"


def test_generic_returns_none_when_no_include_any_entry_hits():
    assert match_generic_title("Beechcraft Bonanza V35", AIRPLANE_RULES) is None


@pytest.mark.parametrize(
    "title",
    [
        "Cessna 172 project, for parts only",
        "Cessna 172 RC plane foam model",
        "Cessna 172 model kit 1/48 scale",
    ],
)
def test_generic_exclude_any_beats_include_any(title):
    assert match_generic_title(title, AIRPLANE_RULES) is None


def test_generic_is_case_insensitive():
    assert match_generic_title("CESSNA 172 SKYHAWK", AIRPLANE_RULES).category == "Airplane"


def test_generic_extracts_units_and_label():
    result = match_generic_title("1976 Cessna 172M, 180hp, low time", AIRPLANE_RULES)
    assert (result.units, result.unit_label) == (180, "hp")


def test_generic_leaves_units_empty_without_a_units_pattern():
    rules = {"categories": {"Widget": {"includeAny": ["widget"], "includeAll": [], "excludeAny": []}}}
    result = match_generic_title("Acme Widget 3000", rules)
    assert (result.category, result.units, result.unit_label) == ("Widget", None, None)


def test_generic_requires_every_include_all_pattern():
    rules = {"categories": {"Bundle": {"includeAny": ["aircraft"], "includeAll": ["projector", "ads-b"]}}}
    assert match_generic_title("Aircraft with projector and ADS-B out", rules).category == "Bundle"
    assert match_generic_title("Aircraft with projector only", rules) is None


def test_generic_supports_an_exclude_only_category():
    rules = {"categories": {"Plane": {"includeAny": [], "includeAll": [], "excludeAny": ["for parts"]}}}
    assert match_generic_title("Whatever this is", rules).category == "Plane"
    assert match_generic_title("Whatever, for parts", rules) is None


def test_generic_returns_the_first_matching_category_in_config_order():
    rules = {"categories": {"First": {"includeAny": ["cessna"]}, "Second": {"includeAny": ["cessna"]}}}
    assert match_generic_title("Cessna 172", rules).category == "First"


def test_generic_accepts_a_bare_category_map():
    rules = {"Airplane": {"includeAny": ["cessna"]}}
    assert match_generic_title("Cessna 172", rules).category == "Airplane"


def test_generic_returns_none_rather_than_raising_without_rules():
    assert match_generic_title("anything", None) is None
    assert match_generic_title("anything", {}) is None


# --- Mode dispatch ----------------------------------------------------------


def test_generic_mode_is_used_when_the_config_says_so():
    match_config = {"mode": "generic", "generic": AIRPLANE_RULES}
    assert match_title("1976 Cessna 172M Skyhawk", match_config).category == "Airplane"
    assert match_title("RTX 5060 Ti 16GB", match_config) is None


def test_pc_behavior_is_unchanged_when_the_config_is_omitted_or_pc():
    assert match_title("ASUS GeForce RTX 5060 Ti 16GB GDDR7 OC").category == "GPU"
    assert match_title("Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200").category == "RAM"
    assert match_title("1976 Cessna 172M Skyhawk") is None
    pc_config = {"mode": "pc", "generic": AIRPLANE_RULES}
    assert match_title("ASUS GeForce RTX 5060 Ti 16GB GDDR7 OC", pc_config).category == "GPU"
    assert match_title("1976 Cessna 172M Skyhawk", pc_config) is None


def test_bundled_example_generic_rules_match_an_airplane_and_reject_a_parts_listing():
    example = json.loads((repo_root() / "config.example.json").read_text(encoding="utf-8"))
    rules = example["matching"]["generic"]
    assert match_generic_title("1976 Cessna 172M, 180hp, IFR equipped", rules).category == "Airplane"
    assert match_generic_title("Cessna 172 for parts, engine siezed", rules) is None


# --- Condition and for-parts helpers ---------------------------------------


def test_item_condition_detection():
    assert item_condition("Refurbished PNY RTX 5060 Ti") == "Refurbished"
    assert item_condition("Open Box ASUS PRIME RTX 5060 Ti") == "Open Box"
    assert item_condition("Used Corsair RM1200x 1200W PSU") == "Used"
    assert item_condition("ASUS PRIME GeForce RTX 5060 Ti 16GB") == "New"


@pytest.mark.parametrize(
    "text",
    [
        "RTX 5060 Ti - FOR PARTS - does not display",
        "1200W PSU, not working, sold as-is",
        "GPU sold as is",
        "Broken RTX 5060 Ti, fan doesn't spin",
        "PSU does not work",
        "GPU shows no power when connected",
        "PC won't boot",
        "GPU has a cracked PCB",
        "Dead GPU, good for parts",
        "PSU for repair, blew a fuse",
        "GPU, parts only, no returns",
        "PSU is nonfunctional",
    ],
)
def test_for_parts_listing_detection(text):
    assert is_for_parts_listing(text) is True


def test_for_parts_listing_negative_cases():
    assert is_for_parts_listing("ASUS PRIME GeForce RTX 5060 Ti 16GB, tested working, excellent condition") is False
    assert is_for_parts_listing("Selling before the deadline, works perfectly") is False
    assert is_for_parts_listing("") is False
    assert is_for_parts_listing(None) is False
