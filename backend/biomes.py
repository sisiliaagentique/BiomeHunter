"""Canonical targets for vanilla Java 1.21.1. Only natural default-world biomes."""

DEFAULT_BIOME = "minecraft:desert"
OVERWORLD = "minecraft:overworld"
NETHER = "minecraft:the_nether"
END = "minecraft:the_end"

_SURFACE = {
    "badlands": "Badlands",
    "bamboo_jungle": "Jungle de bambous",
    "beach": "Plage",
    "birch_forest": "Forêt de bouleaux",
    "cherry_grove": "Bosquet de cerisiers",
    "cold_ocean": "Océan froid",
    "dark_forest": "Forêt sombre",
    "deep_cold_ocean": "Océan froid profond",
    "deep_frozen_ocean": "Océan gelé profond",
    "deep_lukewarm_ocean": "Océan tiède profond",
    "deep_ocean": "Océan profond",
    "desert": "Désert",
    "eroded_badlands": "Badlands érodées",
    "flower_forest": "Forêt fleurie",
    "forest": "Forêt",
    "frozen_ocean": "Océan gelé",
    "frozen_peaks": "Pics gelés",
    "frozen_river": "Rivière gelée",
    "grove": "Bosquet",
    "ice_spikes": "Stalagmites de glace",
    "jagged_peaks": "Pics dentelés",
    "jungle": "Jungle",
    "lukewarm_ocean": "Océan tiède",
    "mangrove_swamp": "Marais à mangroves",
    "meadow": "Prairie",
    "mushroom_fields": "Champs de champignons",
    "ocean": "Océan",
    "old_growth_birch_forest": "Forêt ancienne de bouleaux",
    "old_growth_pine_taiga": "Taïga ancienne de pins",
    "old_growth_spruce_taiga": "Taïga ancienne de sapins",
    "plains": "Plaines",
    "river": "Rivière",
    "savanna": "Savane",
    "savanna_plateau": "Plateau de savane",
    "snowy_beach": "Plage enneigée",
    "snowy_plains": "Plaines enneigées",
    "snowy_slopes": "Pentes enneigées",
    "snowy_taiga": "Taïga enneigée",
    "sparse_jungle": "Jungle clairsemée",
    "stony_peaks": "Pics rocheux",
    "stony_shore": "Côte rocheuse",
    "sunflower_plains": "Plaines de tournesols",
    "swamp": "Marais",
    "taiga": "Taïga",
    "warm_ocean": "Océan chaud",
    "windswept_forest": "Forêt venteuse",
    "windswept_gravelly_hills": "Collines graveleuses venteuses",
    "windswept_hills": "Collines venteuses",
    "windswept_savanna": "Savane venteuse",
    "wooded_badlands": "Badlands boisées",
}
_CAVES = {"deep_dark": "Abîmes", "dripstone_caves": "Cavernes de spéléothèmes",
          "lush_caves": "Cavernes luxuriantes"}
_NETHER = {"basalt_deltas": "Deltas de basalte", "crimson_forest": "Forêt carmin",
           "nether_wastes": "Terres désolées du Nether", "soul_sand_valley": "Vallée des âmes",
           "warped_forest": "Forêt biscornue"}
_END = {"the_end": "L’End", "end_highlands": "Hautes terres de l’End",
        "end_midlands": "Terres moyennes de l’End", "small_end_islands": "Petites îles de l’End",
        "end_barrens": "Terres stériles de l’End"}

BIOMES = {}
for group, dimension, default_y, names in (
    ("Overworld", OVERWORLD, None, _SURFACE),
    ("Grottes", OVERWORLD, 0, _CAVES),
    ("Nether", NETHER, 64, _NETHER),
    ("End", END, 64, _END),
):
    for key, label in names.items():
        BIOMES["minecraft:" + key] = {
            "label": label, "group": group, "dimension": dimension,
            "y": -40 if key == "deep_dark" else default_y,
            "min_y": -64 if dimension == OVERWORLD else 0,
            "max_y": 319 if dimension == OVERWORLD else 255,
        }


def target(biome, y=None):
    if not isinstance(biome, str):
        raise ValueError("Identifiant de biome invalide")
    key = biome if ":" in biome else "minecraft:" + biome
    if key not in BIOMES:
        raise ValueError("Biome absent de la génération naturelle Java 1.21.1")
    info = BIOMES[key]
    if y is None:
        y = info["y"]
    elif type(y) is not int or not info["min_y"] <= y <= info["max_y"]:
        raise ValueError(f"Altitude Y attendue entre {info['min_y']} et {info['max_y']}")
    return key, info["dimension"], y


def center(spawn_x, spawn_z, dimension):
    if dimension == NETHER:
        return spawn_x // 8, spawn_z // 8
    if dimension == END:
        return 100, 0
    return spawn_x, spawn_z


def teleport(dimension, x, y, z):
    if dimension == OVERWORLD:
        return f"/tp @s {x} {y} {z}"
    return f"/execute in {dimension} run tp @s {x} {y} {z}"
