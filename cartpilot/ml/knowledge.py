"""Domain knowledge used by the recommender.

Two kinds of knowledge live here and they are kept apart on purpose:

* ``COMPLEMENTS`` and ``PERSONAS`` only drive the *shopper simulator* that produces training sessions. The models
  never read them directly; they have to learn the patterns from the sessions (and from real orders).
* ``ESSENTIALS`` are explicit, human-written rules ("most phones ship without a charger"). They are shown to the
  shopper as rules, never dressed up as a model prediction.
"""

# kind -> {complementary kind: how often a shopper adds it next (simulator only)}
COMPLEMENTS: dict[str, dict[str, float]] = {
    "smartphones": {"phone_cases": .9, "chargers": .8, "earbuds": .6, "power_bank": .5, "smartwatch": .35, "memory_storage": .3},
    "tablets": {"phone_cases": .6, "chargers": .6, "keyboards": .5, "computer_accessories": .4, "headphones": .3, "memory_storage": .3},
    "laptop": {"computer_accessories": .9, "backpack": .6, "memory_storage": .5, "keyboards": .5, "headphones": .4, "chargers": .3},
    "smartwatch": {"earbuds": .5, "running_shoes": .4, "chargers": .4, "smartphones": .2},
    "earbuds": {"power_bank": .4, "chargers": .3, "smartwatch": .3, "phone_cases": .2},
    "headphones": {"chargers": .3, "computer_accessories": .3, "smart_speakers": .2},
    "televisions": {"tv_accessories": .9, "smart_speakers": .7, "furniture": .2},
    "tv_accessories": {"smart_speakers": .4, "televisions": .1},
    "cameras": {"camera_accessories": .9, "memory_storage": .8, "backpack": .3},
    "camera_accessories": {"memory_storage": .6, "cameras": .1},
    "memory_storage": {"computer_accessories": .3, "camera_accessories": .2},
    "computer_accessories": {"keyboards": .6, "memory_storage": .3, "headphones": .2},
    "keyboards": {"computer_accessories": .7},
    "power_bank": {"chargers": .5, "earbuds": .3},
    "chargers": {"power_bank": .4, "phone_cases": .3},
    "phone_cases": {"chargers": .4},
    "smart_speakers": {"home_decor": .2, "tv_accessories": .2},
    "running_shoes": {"water_bottle": .5, "smartwatch": .4, "shirts": .4, "protein_powder": .3, "yoga_mat": .2},
    "sneakers": {"shirts": .5, "sunglasses": .3, "watches": .3, "backpack": .3},
    "shirts": {"sneakers": .4, "watches": .3, "sunglasses": .3},
    "dresses": {"handbags": .6, "jewellery": .5, "fragrances": .4, "sunglasses": .3, "makeup": .3},
    "ethnic_wear": {"jewellery": .7, "handbags": .3, "fragrances": .3},
    "handbags": {"sunglasses": .4, "jewellery": .3, "fragrances": .3},
    "jewellery": {"handbags": .3, "fragrances": .3},
    "watches": {"sunglasses": .3, "fragrances": .3, "handbags": .2},
    "sunglasses": {"sunscreen": .3, "watches": .2},
    "backpack": {"water_bottle": .5, "power_bank": .4, "rain_jacket": .3},
    "rain_jacket": {"backpack": .5, "running_shoes": .2},
    "yoga_mat": {"water_bottle": .5, "fitness": .4, "protein_powder": .3, "kettlebells": .3},
    "kettlebells": {"protein_powder": .6, "yoga_mat": .4, "water_bottle": .4},
    "fitness": {"protein_powder": .6, "water_bottle": .5, "yoga_mat": .3},
    "sports_equipment": {"water_bottle": .5, "shirts": .3, "running_shoes": .3},
    "protein_powder": {"water_bottle": .6, "kettlebells": .3, "fitness": .3, "green_tea": .3},
    "water_bottle": {"backpack": .3, "yoga_mat": .2},
    "air_fryer": {"kitchen_tools": .7, "groceries": .3, "snacks": .2},
    "kettles": {"green_tea": .6, "beverages": .5, "kitchen_tools": .3},
    "kitchen_appliances": {"kitchen_tools": .6, "groceries": .3},
    "mixer_grinders": {"kitchen_tools": .5, "groceries": .4},
    "large_appliances": {"home_appliances": .4, "kitchen_tools": .2},
    "home_appliances": {"home_decor": .2, "bedding": .2},
    "kitchen_tools": {"groceries": .3, "water_bottle": .2},
    "green_tea": {"kettles": .3, "snacks": .3, "water_bottle": .2},
    "beverages": {"snacks": .6, "groceries": .3},
    "snacks": {"beverages": .6, "groceries": .3},
    "groceries": {"snacks": .4, "beverages": .4, "kitchen_tools": .2},
    "diapers": {"toys": .5, "skin_care": .4},
    "toys": {"diapers": .2},
    "pet_supplies": {"groceries": .1},
    "fragrances": {"makeup": .4, "skin_care": .4, "watches": .2},
    "makeup": {"skin_care": .6, "fragrances": .4, "handbags": .2},
    "skin_care": {"sunscreen": .5, "makeup": .4, "grooming": .2},
    "sunscreen": {"skin_care": .5, "sunglasses": .5, "water_bottle": .2},
    "grooming": {"skin_care": .5, "fragrances": .4},
    "furniture": {"home_decor": .7, "bedding": .4},
    "home_decor": {"furniture": .3, "bedding": .3},
    "bedding": {"home_decor": .5},
}

# Shopper archetypes for the simulator: (id, label, emoji, share, price percentile they tend to buy at, kinds)
PERSONAS: list[tuple[str, str, str, float, float, dict[str, float]]] = [
    ("tech", "Tech explorer", "🧑‍💻", .18, .70, {"smartphones": 5, "tablets": 2, "laptop": 3, "earbuds": 3, "smartwatch": 3,
                                                  "headphones": 2, "computer_accessories": 2, "keyboards": 1, "power_bank": 1,
                                                  "televisions": 1, "cameras": 1}),
    ("fitness", "Fitness first", "🏃", .12, .50, {"running_shoes": 4, "smartwatch": 3, "yoga_mat": 3, "kettlebells": 2,
                                                  "protein_powder": 3, "water_bottle": 2, "fitness": 2, "sports_equipment": 2}),
    ("chef", "Home chef", "🍳", .11, .50, {"air_fryer": 3, "kettles": 2, "kitchen_appliances": 3, "mixer_grinders": 2,
                                            "kitchen_tools": 3, "groceries": 3, "beverages": 2, "snacks": 2, "green_tea": 1}),
    ("style", "Style curator", "👗", .14, .62, {"dresses": 3, "shirts": 3, "sneakers": 3, "handbags": 3, "sunglasses": 2,
                                                "watches": 2, "jewellery": 2, "fragrances": 2, "ethnic_wear": 2}),
    ("glow", "Glow & groom", "💄", .09, .55, {"makeup": 3, "skin_care": 4, "sunscreen": 2, "fragrances": 3, "grooming": 3}),
    ("parent", "New parent", "🍼", .07, .45, {"diapers": 5, "toys": 3, "skin_care": 2, "groceries": 2, "home_appliances": 1}),
    ("nest", "Home maker", "🏠", .09, .55, {"furniture": 3, "home_decor": 3, "bedding": 3, "large_appliances": 2,
                                             "home_appliances": 2, "televisions": 2, "smart_speakers": 2}),
    ("creator", "Creator & traveller", "📸", .08, .65, {"cameras": 3, "camera_accessories": 3, "memory_storage": 2, "backpack": 3,
                                                         "power_bank": 2, "rain_jacket": 1, "sunglasses": 1, "earbuds": 1}),
    ("value", "Value hunter", "🏷️", .12, .18, {"earbuds": 2, "chargers": 2, "phone_cases": 2, "groceries": 2, "snacks": 2,
                                               "shirts": 2, "water_bottle": 2, "skin_care": 1, "kitchen_tools": 2, "power_bank": 1}),
]

# anchor kind -> (kind you should not forget, why) - explicit rules, labelled as such in the UI.
ESSENTIALS: dict[str, tuple[str, str]] = {
    "smartphones": ("chargers", "Most new phones ship without a charger in the box"),
    "cameras": ("memory_storage", "A camera cannot shoot without a memory card"),
    "laptop": ("computer_accessories", "A mouse or laptop stand saves your wrists on long days"),
    "televisions": ("tv_accessories", "Check you have a wall mount or a streaming stick"),
    "tablets": ("phone_cases", "A cover protects the screen from the first fall"),
    "smartwatch": ("chargers", "A spare charger keeps the watch alive on trips"),
    "kettlebells": ("yoga_mat", "A mat protects the floor and your knees"),
    "protein_powder": ("water_bottle", "A shaker or bottle for your post-workout scoop"),
    "diapers": ("skin_care", "A rash cream is the usual companion"),
}
