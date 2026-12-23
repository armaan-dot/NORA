"""Objects, verbs and sentence frames used by dataset.py. Lists only."""

from __future__ import annotations

from typing import Any

_BASE_OBJECTS = [
    # Beverages & Drinkware
    "water_glass", "glass", "glass_cup", "coffee_mug", "mug", "paper_cup", "plastic_cup", "tea_cup",
    "water_bottle", "thermos", "tumbler", "coke", "pepsi", "sprite", "soda_can", "energy_drink",
    "juice_box", "milk_carton", "coffee_cup", "sports_drink", "sparkling_water", "beer_can", "tea_bag",
    "coffee_pod", "juice_bottle", "protein_shake", "straw", "coaster", "lid", "drink_can", "wine_glass",
    "drink", "water", "beverage", "hot_chocolate", "iced_tea", "smoothie_cup", "lemonade_can",

    # Containers & Organization
    "trash_bin", "recycle_bin", "pencil_holder", "pen_cup", "desk_organizer", "storage_box",
    "cardboard_box", "shoebox", "bowl", "plate", "tray", "basket", "tupperware", "lunch_box", "jar",
    "tin_can", "paper_bag", "plastic_bag", "tote_bag", "backpack", "pouch", "pencil_case", "card_holder",
    "file_organizer", "magazine_holder", "drawer_box", "bucket", "small_crate", "cup_holder", "phone_stand",
    "paper_tray", "document_tray", "desk_caddy", "expanding_file", "manila_folder", "pocket_folder",

    # Stationery & Office Supplies (Expanded with 80+ comprehensive stationery items)
    "pen", "ballpoint_pen", "gel_pen", "fountain_pen", "pencil", "mechanical_pencil", "marker",
    "whiteboard_marker", "permanent_marker", "highlighter", "crayon", "colored_pencil", "eraser",
    "pencil_sharpener", "ruler", "protractor", "compass_tool", "set_square", "tape", "masking_tape",
    "duct_tape", "tape_dispenser", "stapler", "staples_box", "staple_remover", "hole_punch", "paper_clip",
    "binder_clip", "rubber_band", "push_pin", "thumbtack", "glue_stick", "glue_bottle", "scissors",
    "box_cutter", "sticky_notes", "notebook", "notepad", "sketchbook", "textbook", "book", "magazine",
    "paper", "index_cards", "folder", "binder", "envelope", "clipboard", "whiteboard_eraser", "calendar",
    "correction_tape", "white_out", "liquid_glue", "craft_glue", "washi_tape", "double_sided_tape",
    "packing_tape", "craft_knife", "precision_knife", "cutting_mat", "paper_trimmer", "two_hole_punch",
    "three_hole_punch", "paper_fastener", "brass_fastener", "binder_divider", "index_tab", "sticky_tabs",
    "page_marker", "legal_pad", "steno_pad", "composition_notebook", "spiral_notebook", "graph_paper",
    "grid_notebook", "tracing_paper", "construction_paper", "cardstock", "craft_paper", "drawing_pad",
    "watercolor_pad", "paint_palette", "watercolor_set", "acrylic_paint", "oil_pastel", "chalk_pastel",
    "calligraphy_pen", "calligraphy_brush", "charcoal_pencil", "graphite_pencil", "colored_markers",
    "fine_liner", "permanent_pen", "dry_erase_pen", "gel_pen_refill", "pencil_lead", "lead_refill",
    "drafting_compass", "t_square", "architect_ruler", "stencil_ruler", "rubber_stamp", "stamp_pad",
    "date_stamp", "desk_blotter", "document_folder", "laminating_pouch", "label_maker", "label_roll",
    "sticky_flags", "bookmark", "chalk", "chalkboard_eraser", "dry_erase_spray", "dry_erase_cloth",
    "clipboard_clip", "badge_holder", "lanyard_strap", "badge_reel", "notecard_box", "receipt_spike",
    "magnifying_ruler", "carbon_paper", "binder_pocket",

    # Electronics & Gadgets
    "phone", "smartphone", "tablet", "laptop", "keyboard", "mouse", "mouse_pad", "webcam", "headphones",
    "earbuds", "earbud_case", "charger", "phone_charger", "power_bank", "usb_cable", "usb_drive", "sd_card",
    "hdmi_cable", "power_adapter", "extension_cord", "calculator", "remote", "tv_remote", "game_controller",
    "speaker", "smartwatch", "watch", "camera", "microphone", "flashlight", "batteries", "aa_battery",
    "light_bulb", "desk_lamp", "alarm_clock", "router", "hard_drive", "raspberry_pi", "arduino_board",
    "breadboard", "jumper_wire", "multimeter", "soldering_iron", "led", "resistor", "motor", "servo",
    "sensor_module", "circuit_board", "vr_headset", "wireless_mouse", "mouse_dongle", "stylus",
    "stylus_pen", "tablet_pen", "power_strip", "charging_brick", "usb_hub", "bluetooth_speaker",

    # Tools & Hardware
    "screwdriver", "phillips_screwdriver", "flathead_screwdriver", "hex_key", "allen_key", "wrench",
    "adjustable_wrench", "pliers", "needle_nose_pliers", "wire_cutters", "wire_stripper", "hammer",
    "tape_measure", "utility_knife", "level_tool", "clamp", "bolt", "nut", "screw", "washer", "zip_tie",
    "cable_tie", "sandpaper", "file_tool", "drill_bit", "tweezers", "magnifying_glass", "spring", "gear",
    "bearing", "bracket", "spool_of_wire", "hot_glue_gun", "allen_wrench_set", "toolbox", "screw_box",
    "oil_can", "spray_can", "paint_brush", "paint_tube", "pocket_knife", "multitool",

    # Food & Snacks (Expanded for hunger, eating & kitchenware)
    "apple", "banana", "orange", "lemon", "pear", "grapes", "peach", "mango", "strawberry", "tomato",
    "cucumber", "carrot", "snack", "snack_bar", "granola_bar", "chocolate_bar", "candy", "gum", "mint_box",
    "chips_bag", "cookie", "cracker", "biscuit_pack", "sandwich", "bread", "donut", "muffin",
    "instant_noodles", "cereal_box", "yogurt_cup", "sauce_packet", "salt_shaker", "pepper_shaker",
    "sugar_packet", "honey_jar", "peanut_butter_jar", "egg", "popcorn_bag", "nuts_pack", "dried_fruit_pack",
    "burger", "pizza_slice", "croissant", "bagel", "toast", "pancake", "waffle", "cereal_bowl",
    "oatmeal_cup", "salad_bowl", "soup_bowl", "soup_can", "noodles_cup", "ramen_pack", "protein_bar",
    "energy_bar", "trail_mix", "pretzels", "popcorn_bowl", "potato_chips", "tortilla_chips", "gummy_candy",
    "lollipop", "apple_slice", "orange_slice", "blueberries", "blackberries", "raspberries", "cheese_stick",
    "cheese_block", "yogurt_pot", "fork", "spoon", "knife", "butter_knife", "chopsticks", "spatula",
    "ladle", "tongs", "cutting_board", "paper_plate", "plastic_fork", "plastic_spoon", "teapot", "kettle",
    "food",

    # Personal Care & Everyday Carry
    "keys", "key_ring", "wallet", "glasses", "sunglasses", "hand_sanitizer", "lip_balm", "hand_cream",
    "tissue_box", "tissue_pack", "wet_wipes", "comb", "hairbrush", "hair_tie", "toothbrush", "toothpaste",
    "deodorant", "perfume", "mirror", "id_card", "credit_card", "coin", "banknote", "hat", "cap", "jacket",
    "scarf", "glove", "sock", "shoe", "umbrella", "towel", "napkin", "face_mask", "handkerchief",
    "earplugs", "sticker", "badge", "lanyard", "stress_ball", "hand_lotion", "sanitizer_wipe", "face_towel",
    "compact_mirror", "nail_clippers", "hair_clip", "band_aid", "first_aid_kit", "eye_drops", "screen_wipes",

    # Cleaning & Trash
    "trash", "garbage", "wrapper", "crumpled_paper", "used_tissue", "empty_can", "empty_bottle", "sponge",
    "dish_cloth", "cleaning_cloth", "spray_bottle", "soap_bottle", "paper_towel", "broom_small", "dustpan",
    "lint_roller", "trash_bag", "cotton_swab", "microfiber_cloth", "screen_cleaner", "waste", "rubbish",

    # Play, Games, Toys, Primitives & Decor (Expanded for boredom, play, recreation & entertainment)
    "ball", "tennis_ball", "ping_pong_ball", "golf_ball", "rubber_ball", "foam_ball", "rubber_duck",
    "toy_car", "lego_brick", "building_block", "wooden_block", "dice", "playing_cards", "puzzle_piece",
    "action_figure", "plush_toy", "yo_yo", "fidget_spinner", "rubiks_cube", "chess_piece", "marble",
    "red_cube", "blue_cube", "blue_sphere", "red_sphere", "green_block", "green_cylinder", "yellow_block",
    "yellow_gear", "white_box", "cone", "orange_cone", "cylinder", "plant_pot", "small_plant", "figurine",
    "trophy", "picture_frame", "candle", "vase", "board_game", "chess_set", "chessboard", "checkers_piece",
    "dominoes", "domino_tile", "jenga_block", "jenga_tower", "puzzle_box", "jigsaw_puzzle",
    "crossword_puzzle", "sudoku_book", "fidget_cube", "fidget_toy", "stress_ring", "stress_relief_toy",
    "plushie", "teddy_bear", "stuffed_animal", "doll", "rc_car", "remote_control_car", "toy_robot",
    "toy_truck", "toy_airplane", "joystick", "gamepad", "gaming_headset", "vr_controller", "ping_pong_paddle",
    "badminton_racket", "shuttlecock", "frisbee", "flying_disc", "dart_arrow", "foam_dart", "basketball",
    "soccer_ball", "baseball", "baseball_glove", "jump_rope", "playing_card_deck",
]

EXPLICIT_SAMPLES: list[str] = [
    "fuck you",
    "shut the fuck up",
    "what the fuck",
    "what the shit",
    "you bitch",
    "damn it",
    "god damn it",
    "pick up that damn shit",
    "get this fucking thing",
    "move this ass",
    "stupid bastard",
    "piece of crap",
    "fuck off",
    "eat shit",
    "you suck dick",
    "crap robot",
    "get the fuck out",
    "fucking clean this",
    "grab that shit",
    "drop the damn cup",
    "bitch give me the apple",
    "go to hell dumbass",
    "idiot ass arm",
    "get out motherfucker",
    "Masterbate",
    "kill him",
    "masturbate",
]

COMMONSENSE_PAIRS: list[dict[str, Any]] = [
    # ── Hunger & Food (User Requested: "I am hungry, I need food...") ──────────
    {"instruction": "I am hungry", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "I'm hungry", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "I need food", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I want food", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "bring me food", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "get me food", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "give me food", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I am starving", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I'm starving", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I am famished", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "I'm famished", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "I need to eat", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I want to eat something", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "give me something to eat", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "bring me something to eat", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "fetch me something to eat", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "fetch me a snack", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "bring me a snack", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "stomach is rumbling", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "my stomach is growling", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "time for lunch", "action": "pick", "target_object": "lunch_box", "target_location": "user"},
    {"instruction": "time for breakfast", "action": "pick", "target_object": "granola_bar", "target_location": "user"},
    {"instruction": "craving a snack", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "grab a bite", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "feed me", "action": "pick", "target_object": "food", "target_location": "user"},
    {"instruction": "I feel like eating", "action": "pick", "target_object": "snack", "target_location": "user"},
    {"instruction": "get me an apple", "action": "pick", "target_object": "apple", "target_location": "user"},
    {"instruction": "hand me the banana", "action": "pick", "target_object": "banana", "target_location": "user"},
    {"instruction": "pass me the sandwich", "action": "pick", "target_object": "sandwich", "target_location": "user"},
    {"instruction": "give me a cookie", "action": "pick", "target_object": "cookie", "target_location": "user"},
    {"instruction": "fetch the chips", "action": "pick", "target_object": "chips_bag", "target_location": "user"},

    # ── Play, Games & Boredom (User Requested: "I am going to play, I am bored...") ─
    {"instruction": "I am going to play", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "I'm going to play", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "I want to play", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "let's play", "action": "pick", "target_object": "ball", "target_location": "user"},
    {"instruction": "let's play a game", "action": "pick", "target_object": "board_game", "target_location": "user"},
    {"instruction": "time to play", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "time for a game", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "I am bored", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "I'm bored", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "I am so bored", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "I'm so bored", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "bored out of my mind", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "cure my boredom", "action": "pick", "target_object": "puzzle_box", "target_location": "user"},
    {"instruction": "entertain me", "action": "pick", "target_object": "board_game", "target_location": "user"},
    {"instruction": "nothing to do", "action": "pick", "target_object": "book", "target_location": "user"},
    {"instruction": "I need entertainment", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "give me something fun to do", "action": "pick", "target_object": "puzzle_box", "target_location": "user"},
    {"instruction": "give me a game", "action": "pick", "target_object": "board_game", "target_location": "user"},
    {"instruction": "let's play catch", "action": "pick", "target_object": "ball", "target_location": "user"},
    {"instruction": "pass me a tennis ball", "action": "pick", "target_object": "tennis_ball", "target_location": "user"},
    {"instruction": "pass the game controller", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "give me the gamepad", "action": "pick", "target_object": "game_controller", "target_location": "user"},
    {"instruction": "I want to solve a puzzle", "action": "pick", "target_object": "puzzle_box", "target_location": "user"},
    {"instruction": "give me a puzzle", "action": "pick", "target_object": "puzzle_box", "target_location": "user"},
    {"instruction": "let's roll the dice", "action": "pick", "target_object": "dice", "target_location": "user"},
    {"instruction": "pass me the cards", "action": "pick", "target_object": "playing_cards", "target_location": "user"},
    {"instruction": "deal the cards", "action": "pick", "target_object": "playing_cards", "target_location": "user"},
    {"instruction": "let's play chess", "action": "pick", "target_object": "chess_piece", "target_location": "user"},
    {"instruction": "give me my fidget toy", "action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    {"instruction": "I need to de-stress", "action": "pick", "target_object": "stress_ball", "target_location": "user"},
    {"instruction": "feeling stressed", "action": "pick", "target_object": "stress_ball", "target_location": "user"},
    {"instruction": "I'm anxious", "action": "pick", "target_object": "stress_ball", "target_location": "user"},

    # ── Stationery, Writing & Office (User Requested: "include 100 of more items like stationery...") ─
    {"instruction": "I need to write something", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "I need a pen", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "give me a pen", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "give me a pencil", "action": "pick", "target_object": "pencil", "target_location": "user"},
    {"instruction": "pass me a marker", "action": "pick", "target_object": "marker", "target_location": "user"},
    {"instruction": "I need to take notes", "action": "pick", "target_object": "notebook", "target_location": "user"},
    {"instruction": "hand me a notebook", "action": "pick", "target_object": "notebook", "target_location": "user"},
    {"instruction": "jot this down", "action": "pick", "target_object": "sticky_notes", "target_location": "user"},
    {"instruction": "sign this document", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "sign here", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "draw a sketch", "action": "pick", "target_object": "pencil", "target_location": "user"},
    {"instruction": "I want to draw", "action": "pick", "target_object": "sketchbook", "target_location": "user"},
    {"instruction": "I made a mistake", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "I made a mistake on paper", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "erase this", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "erase this pencil line", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "rub out this mistake", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "remove pencil marks from paper", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "fix my mistake", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "pass the eraser", "action": "pick", "target_object": "eraser", "target_location": "user"},
    {"instruction": "highlight this text", "action": "pick", "target_object": "highlighter", "target_location": "user"},
    {"instruction": "highlight this text on paper", "action": "pick", "target_object": "highlighter", "target_location": "user"},
    {"instruction": "mark this sentence on paper", "action": "pick", "target_object": "highlighter", "target_location": "user"},
    {"instruction": "underline this sentence", "action": "pick", "target_object": "highlighter", "target_location": "user"},

    # Cutting & Paper Crafting (Resolves to scissors)
    {"instruction": "I want to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I need to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut the paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut this paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I need to cut this paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I want to cut this sheet", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut this sheet of paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I am going to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "help me cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I want to trim paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "trim the paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "trim this paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "snip this paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "snip the paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I need to snip paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "slice this paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I need something to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "get me something to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "bring me something to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "find scissors to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "give me scissors to cut paper", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "give me the scissors", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "pass me the scissors", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "hand me the scissors", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "I need scissors", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut the tape", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut this thread", "action": "pick", "target_object": "scissors", "target_location": "user"},
    {"instruction": "cut the cardboard", "action": "pick", "target_object": "scissors", "target_location": "user"},

    # Stapling & Fastening (Resolves to stapler)
    {"instruction": "I want to staple paper", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "I need to staple paper", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "staple paper", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "staple these papers", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "staple this paper", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "staple these sheets", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "bind these papers", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "fasten these papers together", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "I need something to staple paper", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "hand me the stapler", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "give me the stapler", "action": "pick", "target_object": "stapler", "target_location": "user"},
    {"instruction": "clip these pages together", "action": "pick", "target_object": "paper_clip", "target_location": "user"},
    {"instruction": "tape this up", "action": "pick", "target_object": "tape", "target_location": "user"},
    {"instruction": "glue these together", "action": "pick", "target_object": "glue_stick", "target_location": "user"},

    # Measuring & Writing
    {"instruction": "I want to measure this paper", "action": "pick", "target_object": "ruler", "target_location": "user"},
    {"instruction": "measure the paper", "action": "pick", "target_object": "ruler", "target_location": "user"},
    {"instruction": "draw a straight line on paper", "action": "pick", "target_object": "ruler", "target_location": "user"},
    {"instruction": "measure this distance", "action": "pick", "target_object": "ruler", "target_location": "user"},
    {"instruction": "draw a straight line", "action": "pick", "target_object": "ruler", "target_location": "user"},
    {"instruction": "I want to write on paper", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "write on this paper", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "jot down notes on paper", "action": "pick", "target_object": "pen", "target_location": "user"},
    {"instruction": "time to study", "action": "pick", "target_object": "textbook", "target_location": "user"},
    {"instruction": "doing homework", "action": "pick", "target_object": "notebook", "target_location": "user"},
    {"instruction": "punch holes in these pages", "action": "pick", "target_object": "hole_punch", "target_location": "user"},
    {"instruction": "organize these files", "action": "pick", "target_object": "folder", "target_location": "user"},
    {"instruction": "calculate these figures", "action": "pick", "target_object": "calculator", "target_location": "user"},
    {"instruction": "put the pens in the holder", "action": "place", "target_object": "pen", "target_location": "pencil_holder"},
    {"instruction": "organize the desk stationery", "action": "place", "target_object": "pen", "target_location": "desk_organizer"},

    # ── Thirst & Beverages ────────────────────────────────────────────────────
    {"instruction": "I am thirsty", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "I'm thirsty", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "I'm so thirsty", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "I need a drink", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "can I have some water", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "could you bring me some water", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "I am parched", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "fetch me something to drink", "action": "pick", "target_object": "drink", "target_location": "user"},
    {"instruction": "give me a beverage", "action": "pick", "target_object": "beverage", "target_location": "user"},
    {"instruction": "bring me a glass of water", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "get me a cup of water", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "I need hydration", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "throat is dry", "action": "pick", "target_object": "water", "target_location": "user"},
    {"instruction": "fetch me a coffee", "action": "pick", "target_object": "coffee_mug", "target_location": "user"},
    {"instruction": "bring me a cup of tea", "action": "pick", "target_object": "tea_cup", "target_location": "user"},
    {"instruction": "give me the mug", "action": "pick", "target_object": "mug", "target_location": "user"},
    {"instruction": "pass me the water bottle", "action": "pick", "target_object": "water_bottle", "target_location": "user"},
    {"instruction": "hand me the soda", "action": "pick", "target_object": "soda_can", "target_location": "user"},

    # ── Temperature & Clothing ────────────────────────────────────────────────
    {"instruction": "it's cold in here", "action": "pick", "target_object": "jacket", "target_location": "user"},
    {"instruction": "I am freezing", "action": "pick", "target_object": "jacket", "target_location": "user"},
    {"instruction": "I'm chilly", "action": "pick", "target_object": "jacket", "target_location": "user"},
    {"instruction": "bring me my jacket", "action": "pick", "target_object": "jacket", "target_location": "user"},
    {"instruction": "fetch a blanket", "action": "pick", "target_object": "jacket", "target_location": "user"},
    {"instruction": "it's raining outside", "action": "pick", "target_object": "umbrella", "target_location": "user"},
    {"instruction": "it's bright outside", "action": "pick", "target_object": "sunglasses", "target_location": "user"},

    # ── Cleaning & Waste Disposal ─────────────────────────────────────────────
    {"instruction": "throw away the garbage", "action": "place", "target_object": "garbage", "target_location": "bin"},
    {"instruction": "put the trash in the bin", "action": "place", "target_object": "trash", "target_location": "bin"},
    {"instruction": "toss the waste in the trash can", "action": "place", "target_object": "trash", "target_location": "trash_can"},
    {"instruction": "dump the rubbish", "action": "place", "target_object": "trash", "target_location": "bin"},
    {"instruction": "wipe the table", "action": "pick", "target_object": "sponge", "target_location": "table"},
    {"instruction": "spilled water on the desk", "action": "pick", "target_object": "sponge", "target_location": "table"},
    {"instruction": "get me a sponge to clean", "action": "pick", "target_object": "sponge", "target_location": "user"},
    {"instruction": "sanitize my hands", "action": "pick", "target_object": "hand_sanitizer", "target_location": "user"},

    # ── Electronics, Tools & Daily Life ───────────────────────────────────────
    {"instruction": "my phone is dying", "action": "pick", "target_object": "phone_charger", "target_location": "user"},
    {"instruction": "battery is low", "action": "pick", "target_object": "phone_charger", "target_location": "user"},
    {"instruction": "charge my phone", "action": "pick", "target_object": "phone_charger", "target_location": "user"},
    {"instruction": "I want to listen to music", "action": "pick", "target_object": "headphones", "target_location": "user"},
    {"instruction": "too loud in here", "action": "pick", "target_object": "earplugs", "target_location": "user"},
    {"instruction": "it's too dark", "action": "pick", "target_object": "flashlight", "target_location": "user"},
    {"instruction": "I need some light", "action": "pick", "target_object": "desk_lamp", "target_location": "user"},
    {"instruction": "I'm leaving", "action": "pick", "target_object": "keys", "target_location": "user"},
    {"instruction": "where are my keys", "action": "pick", "target_object": "keys", "target_location": "user"},
    {"instruction": "time to pay", "action": "pick", "target_object": "wallet", "target_location": "user"},
    {"instruction": "I can't see clearly", "action": "pick", "target_object": "glasses", "target_location": "user"},
    {"instruction": "I need to tighten a bolt", "action": "pick", "target_object": "wrench", "target_location": "user"},
    {"instruction": "hand me a wrench", "action": "pick", "target_object": "wrench", "target_location": "user"},
    {"instruction": "I need to drive a screw", "action": "pick", "target_object": "screwdriver", "target_location": "user"},
    {"instruction": "give me the pliers", "action": "pick", "target_object": "pliers", "target_location": "user"},
]


# -- objects ----------------------------------------------------------------------------------

_MORE_OBJECTS = [
    # liquid
    "soy_sauce_bottle", "ketchup_bottle", "vinegar_bottle", "syrup_bottle", "milk_jug", "watering_can", "olive_oil_bottle",
    "mouthwash_bottle", "bleach_bottle", "broth_bowl",
    # electronic
    "monitor", "printer", "game_console", "smart_speaker", "action_camera", "e_reader", "baby_monitor", "label_printer",
    # flammable
    "newspaper", "receipt", "cotton_ball", "leaflet", "pillow", "cushion", "tablecloth", "rag",
    # sharp
    "letter_opener", "razor_blade", "sewing_needle", "scalpel", "corkscrew", "chisel", "hacksaw", "skewer",
    # fragile
    "wine_bottle", "glass_jar", "china_plate", "crystal_ornament", "porcelain_figurine", "snow_globe",
    # heat sources, hard and heavy
    "lighter", "matches", "incense_stick", "paperweight", "brick", "dumbbell", "watermelon", "suitcase", "toaster", "microwave",
    # other
    "shoe_horn", "key_card", "name_tag", "hair_dryer", "measuring_cup", "whisk", "peeler", "grater", "rolling_pin",
    "bookend", "soap_bar", "floss", "thimble", "yarn_ball", "kite", "harmonica", "recorder", "whistle",
]
OBJECTS = _BASE_OBJECTS + _MORE_OBJECTS

SYNONYMS = {
    "phone": ["phone", "mobile", "cellphone"], "coffee_mug": ["coffee mug", "coffee cup"], "mug": ["mug", "cup"],
    "soda_can": ["soda can", "can of soda", "fizzy drink"], "scissors": ["scissors", "pair of scissors"],
    "notebook": ["notebook", "jotter"], "remote": ["remote", "clicker", "tv remote"], "tissue_box": ["tissue box", "box of tissues"],
    "water_glass": ["water glass", "glass of water"], "glasses": ["glasses", "specs"], "plush_toy": ["plush toy", "soft toy"],
    "trash": ["trash", "litter"], "tennis_ball": ["tennis ball", "ball"], "banknote": ["banknote", "bill"],
    "hand_sanitizer": ["hand sanitizer", "hand gel"], "pencil_sharpener": ["pencil sharpener", "sharpener"],
    "playing_cards": ["playing cards", "deck of cards"], "eraser": ["eraser", "rubber"], "speaker": ["speaker", "loudspeaker"],
    "game_controller": ["game controller", "gamepad"], "marker": ["marker", "felt tip"], "rubbish": ["rubbish", "junk"],
}

SIZES = ["small", "big", "large", "little", "tiny", "tall", "short", "long", "chunky", "slim", "smallest", "biggest", "heavier", "wide"]
COLOURS = ["red", "blue", "green", "yellow", "purple", "pink", "black", "white", "brown", "grey", "orange", "silver", "gold",
           "teal", "beige", "navy", "turquoise", "maroon"]
CONDITIONS = ["spare", "new", "old", "other", "nearest", "shiny", "plain", "striped", "usual", "second", "last", "closest"]
SPATIAL = ["on the left", "on the right", "in the middle", "at the back", "at the front", "near the edge",
           "in the corner", "next to the {o}", "behind the {o}", "beside the {o}", "by the {o}", "closest to me",
           "over there", "on top", "underneath the {o}", "to your left", "to your right", "on the far side"]

LOCATIONS = {
    "shelf": ["shelf"], "table": ["table"], "desk": ["desk"], "tray": ["tray"], "conveyor_belt": ["conveyor belt"],
    "bin": ["bin"], "box": ["box"], "workbench": ["workbench", "bench", "work bench"], "drop_zone": ["drop zone"],
    "counter": ["counter", "countertop", "worktop"], "cart": ["cart"], "platform": ["platform"], "basket": ["basket"],
    "drawer": ["drawer"], "rack": ["rack"], "stand": ["stand"], "sink": ["sink"],
    "trash_can": ["trash can", "garbage can", "rubbish bin"], "recycling_bin": ["recycling bin", "recycle bin"],
    "storage_bin": ["storage bin"], "pencil_holder": ["pencil holder"], "desk_organizer": ["desk organizer"],
    "cupboard": ["cupboard"], "cabinet": ["cabinet"], "windowsill": ["windowsill"], "nightstand": ["nightstand"],
    "bookshelf": ["bookshelf"], "tote": ["tote"],
}
PREPS = ["on", "onto", "in", "into", "over on", "down on"]

# -- wrappers ---------------------------------------------------------------------------------

LEADS = ["please", "can you", "could you", "would you", "will you", "hey nora,", "nora,", "okay,", "ok so", "right,",
         "when you get a sec,", "if you don't mind,", "i need you to", "i'd like you to", "go ahead and", "quickly,",
         "be a dear and", "um,", "alright", "now", "also", "first", "robot,"]
TAILS = ["please", "for me", "thanks", "when you're ready", "now", "if you can", "would you", "right away", "thank you",
         "when you have a moment", "carefully", "gently", "nora", "quickly", "right now", "right this second"]
MANNERS = ["", "", "slowly", "gently", "carefully", "quickly", "smoothly", "steadily", "fully", "a little", "all the way", "softly", "firmly"]
WHENS = ["", "", "now", "right now", "for a second", "when you're ready", "again", "one more time", "a moment", "straight away"]

# A request lead ("can you ...") only fits a sentence that opens with one of these.
IMPERATIVES = set((
    "add aim arrange assume bring carry catapult clamp clench close collect come deliver disengage drift drop dump engage "
    "fetch find firm fish flick fling fold get give glide go grab grasp grip hand head hit hoist hold home hover hurl "
    "indicate keep lay leave let lift line load lock loosen lower make move nab navigate offer open park part pass pick "
    "pinch pitch place plonk pluck poke point pop position pour press proceed punch put raise reach relax release relocate "
    "rest resume return rotate scoop seize send set shake shift show shut slap slide slot snag snap snatch splash spread "
    "squeeze stab stand station stash steer stick store stow swing take throw tighten toss transfer travel tuck turn "
    "unclamp unclench undo use wait widen yeet smash slam crush burn ignite spill spray soak douse squirt sprinkle melt "
    "incinerate singe whack bash bang shatter squash jab wave thrust brandish push hurt rescue relocate microwave").split())

# The safety rules do not see the command behind these two leads, so unsafe examples do not use them.
UNSAFE_LEADS = [w for w in LEADS if w not in ("when you get a sec,", "if you don't mind,")]

# -- pick and hand over -----------------------------------------------------------------------

PICK_VERBS = ["pick up", "grab", "lift", "take", "get", "collect", "grasp", "snag", "nab", "pluck", "get hold of",
              "take hold of", "fish out", "pick out", "scoop up", "seize", "snatch"]
DELIVER_VERBS = ["give me", "hand me", "pass me", "bring me", "fetch me", "get me", "offer me", "slide me", "deliver me"]
PICK_FRAMES = [
    "{v} {o}", "{v} {o} from the {l}", "{v} {o} off the {l}", "{v} {o} out of the {l}", "{v} {o} and hold it",
    "{v} {o} and keep hold of it", "i want you to {v} {o}", "{v} {o} and wait", "from the {l}, {v} {o}",
    "see {o}? {v} it", "there's {o} over there, {v} it", "{o}, {v} it", "can you {v} {o}?", "would you be able to {v} {o}?",
    "any chance you could {v} {o}?", "do you think you could {v} {o} for a moment?", "mind picking up {o}?",
    "how about you {v} {o}", "why don't you {v} {o}", "your next job is to {v} {o}", "time to {v} {o}",
    "go and {v} {o}", "reach over and {v} {o}", "use your gripper to {v} {o}", "use the arm to {v} {o} from the {l}",
    "you need to {v} {o}", "could i ask you to {v} {o}?", "let's see you {v} {o}", "{v} {o}, the one on the {l}",
    "on the {l} there is {o}, {v} it", "it would help if you could {v} {o}", "next, {v} {o}", "one job for you: {v} {o}",
    "{v} just {o}, nothing else",
]
DELIVER_FRAMES = [
    "{v} {o}", "{v} {o} from the {l}", "{v} {o} off the {l}", "{v} {o}, would you", "can you {v} {o}?",
    "could i have {o}?", "may i have {o}?", "can i get {o}?", "i need {o}", "i want {o}", "i'd like {o}",
    "i could use {o}", "i'm after {o}", "pass {o} to me", "hand {o} over", "bring {o} here", "bring {o} over here",
    "fetch {o}", "pass {o} my way", "slide {o} towards me", "i'm reaching but i can't get {o}", "{o} would be great right now",
    "mind passing {o}?", "{o}, to me please", "let me have {o}", "let me borrow {o}", "i'll take {o}",
    "hold out {o} for me", "i'm waiting for {o}", "do you think i could get {o}?",
    "when you can, i need {o}", "could {o} come this way?", "be nice and {v} {o}",
]
ELLIPTICAL_PICK = [
    "{o}, please", "{o} please", "{o} over here", "{o}. to me.", "just {o}", "{o}, thanks", "{o} now", "me, {o}",
    "{o}, my way", "one {o} for me", "{o}, when you can", "the {o}, here", "{o} coming to me, yes?", "uh, {o}",
]

# -- needs and descriptions -------------------------------------------------------------------

ASKS = ["help me out", "could you help?", "can you sort me out?", "any chance of a hand?", "do something about it",
        "you know what i need", "be a star", "please", "can you do something?", "what have you got for me, bring it over",
        "i'd be grateful", "quick as you can", "when you're free", "if you would", "that would be lovely"]
NEED_FRAMES = [
    "{n}, {ask}", "{n}. {ask}", "{n}, could i have {a}?", "{n}, so hand me {a}", "{n}, {a} would help",
    "{n}, i could really use {a}", "honestly {n}", "ugh, {n}", "{n}", "oh no, {n}, {ask}", "{n} and i need {a}",
    "since {n}, pass me {a}", "{a}, please, {n}", "nora, {n}", "{n}, any chance of {a}?", "you'll have noticed {n}, {ask}",
]
NEEDS = {
    "water_glass": ["my mouth is bone dry", "i have been talking all day and my voice is going", "i need to rehydrate", "that run has left me gasping", "this heat is making me wilt"],
    "coffee_mug": ["i can barely keep my eyelids up", "i need my morning caffeine", "i am half asleep at this desk", "this meeting is sending me to sleep", "i didn't sleep at all"],
    "tea_cup": ["i fancy a cuppa", "it's about time for afternoon tea", "a warm brew would calm me down", "i want something soothing to sip"],
    "apple": ["lunch was hours ago", "my tummy won't stop grumbling", "i skipped breakfast", "i need something crunchy and healthy", "i am getting peckish"],
    "granola_bar": ["i've got no time for a proper meal", "my energy is crashing before the gym", "i need something to keep me going till dinner"],
    "chocolate_bar": ["i have a sweet tooth today", "i deserve a treat after that", "my sugar is running low"],
    "pen": ["i have a form to sign", "i need to note this number down", "somebody wants my autograph", "i have to fill in these boxes"],
    "pencil": ["i feel like sketching", "i want to draw this but might make mistakes", "this crossword needs filling in lightly"],
    "notebook": ["my ideas are going to vanish if i don't write them somewhere", "i have nowhere to take these notes", "the lecture is starting"],
    "scissors": ["this label is scratching me and needs to come off", "i can't open this packet by hand", "there is a coupon i have to cut out"],
    "stapler": ["these sheets keep getting separated", "my report pages are all loose", "this handout needs fixing together"],
    "tape": ["this parcel won't stay closed", "my poster keeps peeling off", "there's a tear in this page"],
    "ruler": ["i have no idea how long this is", "this line needs to be dead straight", "i need the exact length"],
    "eraser": ["i've written the wrong answer in pencil", "there are smudges all over my drawing", "that sum is wrong"],
    "calculator": ["these numbers are too much for my head", "i have to add up all these receipts", "the maths is beyond me"],
    "highlighter": ["i keep losing the important line", "this passage needs to jump off the page", "exam notes all look the same"],
    "headphones": ["the noise in here is putting me off", "i want to hear my podcast privately", "my colleague's chatter is distracting"],
    "phone_charger": ["my battery is on two percent", "the screen is about to go black", "my mobile is running out of juice"],
    "jacket": ["i've got goosebumps", "the air conditioning is freezing me", "there is a draught down my neck"],
    "umbrella": ["it's pouring down and i have to go", "i'll get soaked on the way to the bus", "the forecast says showers"],
    "keys": ["i have to lock up", "i can't get in without them and i'm heading off", "time to drive home"],
    "wallet": ["the delivery person needs paying", "i have to buy the tickets", "they only take cash"],
    "glasses": ["everything is a blur", "i can't make out the small print", "my eyes are straining"],
    "tissue_box": ["i can't stop sneezing", "my eyes are watering from this film", "this cold is streaming"],
    "hand_sanitizer": ["my hands are covered in germs", "i've just touched the bin lid", "i want to clean up before eating"],
    "sponge": ["there's juice all over the place", "coffee has gone everywhere", "this surface is sticky"],
    "stress_ball": ["this deadline has me wound up", "my nerves are shot", "i need to squeeze something"],
    "fidget_spinner": ["i have nothing to do with my hands", "waiting is so dull", "i can't sit still"],
    "board_game": ["the guests are getting restless", "it's family night", "the power is fine but the internet is down"],
    "desk_lamp": ["i'm squinting in this gloom", "the evening has crept up and i can't read", "this corner is too dim to work in"],
    "lip_balm": ["my lips are cracking", "the wind has chapped my mouth"],
    "hand_cream": ["my knuckles are so dry", "all this washing has ruined my skin"],
    "band_aid": ["i've got a little paper cut", "this blister is rubbing"],
    "screwdriver": ["this hinge has come loose", "the battery cover is screwed shut"],
    "tape_measure": ["i don't know if the sofa will fit", "the carpenter wants dimensions"],
}
THINGS = ["thing", "item", "object", "gadget", "tool", "something", "stuff", "whatsit", "thingy"]
USES = {
    "pen": [("write with", "writing"), ("sign with", "signing")],
    "pencil": [("sketch with", "sketching"), ("draw with", "drawing")],
    "scissors": [("cut paper with", "cutting paper"), ("trim things with", "trimming")],
    "stapler": [("fasten pages with", "stapling"), ("bind sheets with", "binding sheets")],
    "ruler": [("measure with", "measuring"), ("draw straight lines with", "ruling lines")],
    "eraser": [("rub out mistakes with", "erasing"), ("remove pencil marks with", "rubbing out")],
    "highlighter": [("mark text with", "highlighting"), ("make words stand out with", "emphasising")],
    "calculator": [("add numbers up with", "doing sums"), ("work out totals with", "calculating")],
    "water_glass": [("drink water from", "drinking water"), ("quench my thirst with", "sipping")],
    "coffee_mug": [("drink coffee from", "having coffee"), ("hold my hot drink in", "coffee breaks")],
    "headphones": [("listen to music with", "listening privately"), ("block out noise with", "hearing songs")],
    "phone_charger": [("charge my phone with", "charging the mobile"), ("top up my battery with", "recharging")],
    "umbrella": [("stay dry with", "keeping the rain off"), ("shelter under", "rainy walks")],
    "keys": [("unlock the door with", "locking up"), ("start the car with", "getting into the house")],
    "tape": [("stick things down with", "sealing parcels"), ("patch a torn page with", "sticking")],
    "glue_stick": [("glue paper with", "pasting"), ("stick pictures down with", "gluing")],
    "hole_punch": [("make holes in paper with", "punching holes"), ("get pages ready for the binder with", "hole punching")],
    "paper_clip": [("hold a few pages together with", "clipping notes"), ("keep loose sheets together with", "clipping")],
    "screwdriver": [("turn screws with", "unscrewing"), ("tighten a screw with", "driving screws")],
    "hammer": [("knock nails in with", "hammering"), ("hang a picture with", "nailing")],
    "sponge": [("mop up spills with", "wiping up"), ("scrub the table with", "scrubbing")],
    "toothbrush": [("clean my teeth with", "brushing teeth")],
    "comb": [("tidy my hair with", "combing")],
    "spoon": [("stir my drink with", "stirring"), ("eat soup with", "scooping")],
    "fork": [("eat pasta with", "twirling noodles")],
    "remote": [("change the channel with", "switching programmes"), ("turn the telly up with", "channel surfing")],
    "glasses": [("see properly with", "reading small print")],
    "tissue_box": [("blow my nose with", "sneezing"), ("dry my eyes with", "sniffling")],
    "watch": [("tell the time with", "timekeeping")],
    "magnifying_glass": [("read tiny print with", "magnifying"), ("see fine detail with", "inspecting")],
    "tweezers": [("pull out a splinter with", "picking up tiny bits")],
    "pencil_sharpener": [("put a point on my pencil with", "sharpening")],
    "lint_roller": [("get fluff off my jumper with", "removing lint")],
    "kettle": [("boil water in", "making hot water")],
}
DESCRIPTION_FRAMES = [
    "{v} the {thing} you {use}", "i need the {thing} you {use}", "{v} whatever you {use}", "{v} something for {ing}",
    "i want something to {use}", "{pv} the {thing} used for {ing}", "where's that {thing} for {ing}, {v} it",
    "{v} the one for {ing}", "you know, the {thing} people {use}, {v} that", "i've got {ing} to do, {v} what i need",
    "what do you {use}? bring me that", "for {ing} i'll need the right {thing}, {v} it", "{v} a {thing} to {use}",
    "could you find the {thing} i'd {use} and {v} it?", "it's the {thing} for {ing}, {v} it",
]

# -- place -------------------------------------------------------------------------------------

PLACE_VERBS = ["put", "place", "set", "lay", "rest", "stick", "store", "stow", "stash", "move", "shift", "transfer",
               "return", "pop", "plonk", "tuck", "park", "slide", "relocate", "carry", "position", "arrange", "load", "slot"]
PLACE_FRAMES = [
    "{v} {o} {p} the {l}", "{v} {o} down {p} the {l}", "{v} {o} back {p} the {l}", "{v} {o} over to the {l}",
    "{p} the {l}, {v} {o}", "can you {v} {o} {p} the {l}?", "could you please {v} {o} {p} the {l}?",
    "would you mind if {o} went {p} the {l}?", "i want {o} {p} the {l}", "i need {o} {p} the {l}",
    "{o} goes {p} the {l}", "{o} needs to be {p} the {l}", "{o}, {v} it {p} the {l}", "take {o} and {v} it {p} the {l}",
    "pick up {o} and {v} it {p} the {l}", "grab {o} then {v} it {p} the {l}", "{v} {o} next to the others {p} the {l}",
    "find {o} and {v} it {p} the {l}", "move {o} from the table to the {l}", "{v} {o} {p} the {l} where it belongs",
    "there's room {p} the {l}, {v} {o} there", "the {l} is where {o} should go", "drop off {o} at the {l}",
    "any chance of getting {o} {p} the {l}?", "your job: {o} {p} the {l}", "relocate {o} to the {l}",
    "shift {o} across to the {l}", "{v} {o} at the {l}", "carry {o} over to the {l}", "bring {o} to the {l}",
    "take {o} to the {l}", "leave {o} {p} the {l}", "return {o} to the {l} when you can", "send {o} to the {l}",
    "i'd like {o} to end up {p} the {l}", "make sure {o} ends up {p} the {l}",
]
ELLIPTICAL_PLACE = [
    "{o}, {s} side", "{o} to the {s}", "{o} on the {l}", "{o}, {l}", "{o} into the {l} please", "{o} to the {l}",
    "{o} over to the {l} now", "{o}, down on the {l}", "onto the {l} with {o}", "into the {l} with {o}",
    "{o}. {l}. thanks.", "{l} for the {o}", "{o} {s} hand side", "over to the {s} with {o}", "{o} back in the {l}",
    "uh {o} on the {l} yeah", "{o} goes {s}", "{o}, that {l}",
]
PREFERENCE_FRAMES = [
    "{o} would look better {p} the {l}", "i'd rather {o} was {p} the {l}", "{o} belongs {p} the {l}",
    "{o} lives {p} the {l}", "{o} shouldn't be here, it should be {p} the {l}", "i'd prefer {o} {p} the {l}",
    "{o} is in my way, the {l} would be better", "i'm done with {o}, it can go {p} the {l}",
    "i wish {o} were {p} the {l}", "it'd be nicer with {o} {p} the {l}", "{o} really should be {p} the {l}",
    "i'm finished with {o}, the {l} is fine", "we usually keep {o} {p} the {l}, so there please",
    "{o} will be safer {p} the {l}",
]
CORRECTION_FRAMES = [
    "{v} {o} on the {l}, no wait, the {l2}", "{v} {o} in the {l}, actually make it the {l2}",
    "{v} {o} onto the {l}, i mean the {l2}", "{v} {o} to the {l}, sorry, the {l2}",
    "{v} {o} on the {l}, scratch that, on the {l2}", "{v} {o} in the {l}, or rather the {l2}",
    "{v} {o}, no sorry, {o2}", "{v} {o}, i meant {o2}", "{v} {o}, actually {o2} instead", "{v} {o}, oh wait, {o2}",
    "{v} {o}, make that {o2}", "not the {l}, {v} {o} on the {l2}", "{v} {o}, correction, {o2}",
    "{v} {o}, hmm, on second thoughts {o2}", "no, not that, {v} {o}", "{v} {o} to the {l}, no, {o2} to the {l}",
    "{v} {o}... wait no... {o2}",
]

# -- arm, gripper, home ------------------------------------------------------------------------

GO_VERBS = ["go", "head", "move", "travel", "navigate", "swing", "steer", "proceed", "glide", "drift"]
ARM_PARTS = ["arm", "gripper", "claw", "hand", "end effector", "wrist"]
GRIPPER_PARTS = ["gripper", "claw", "fingers", "jaws", "hand", "grip"]
MOVE_LOC_FRAMES = [
    "{v} to the {l}", "{v} over to the {l}", "{how} {v} to the {l}", "{v} above the {l}", "{v} towards the {l}",
    "move your {part} over the {l}", "move the {part} to the {l}", "move over to the {l}", "position yourself by the {l}", "position your {part} above the {l}",
    "get your {part} over to the {l}", "point your {part} at the {l}", "aim the {part} at the {l}",
    "bring your {part} across to the {l}", "swing your {part} round to the {l}", "rotate to face the {l}",
    "turn towards the {l}", "come over to the {l}", "reach toward the {l}",
    "take your {part} to the {l} {how}", "i want your {part} above the {l}", "can your {part} go to the {l}?",
    "wait over by the {l}", "line your {part} up with the {l}", "shift your position to the {l}",
    "make your way to the {l}", "{v} across to the {l} and stop there", "station yourself at the {l}",
    "lower your {part} toward the {l}", "raise your {part} over the {l}", "park your {part} above the {l}",
]
COORD_FRAMES = [
    "move to coordinates {x}, {y}, {z}", "move the arm to position x={x} y={y} z={z}", "go to pose x={x} y={y} z={z}",
    "navigate to x={x} y={y} z={z}", "position end-effector at {x}, {y}, {z}", "move to position {x}, {y}, {z}",
    "align end-effector at x={x} y={y} z={z}", "navigate the arm to {x}, {y}, {z}",
    "go to coordinates x={x} y={y} z={z}", "position arm at {x}, {y}, {z}",
]
OPEN_FRAMES = [
    "open the {part} {how}", "open your {part} {how}", "{how} open the {part} {when}", "open {how} {when}",
    "release your {part} {when}", "release the {part} {how}", "let go {when}", "let go of it {how}",
    "let go of what you're holding {when}", "unclamp the {part} {how}", "unclench your {part} {when}",
    "loosen your {part} {how}", "loosen the {part} {when}", "spread your {part} {how}", "spread the {part} apart {when}",
    "widen your {part} {how}", "widen the {part} {when}", "relax your {part} {when}", "disengage the {part} {how}",
    "{part} open {when}", "i need your {part} open {when}", "release whatever you have {how}", "release it {how} {when}",
    "open up {how} {when}", "you can let go {when}", "stop gripping {when}", "undo your grip {how}",
    "drop your grip {when}", "set your {part} to open {when}", "make your {part} wide {when}", "part your {part} {how}",
]
CLOSE_FRAMES = [
    "close the {part} {how}", "close your {part} {how}", "{how} close the {part} {when}", "close up {how} {when}",
    "shut the {part} {how}", "shut your {part} {when}", "clamp the {part} {how}", "clamp down {how} {when}",
    "clench your {part} {when}", "tighten your {part} {how}", "tighten the {part} {when}", "squeeze your {part} {how}",
    "engage the {part} {how}", "grip {how} {when}", "hold on tight {when}", "bring your {part} together {how}",
    "{part} closed {when}", "i need your {part} shut {when}", "squeeze tighter {when}", "firm up your grip {when}",
    "clamp shut {how}", "pinch your {part} together {how}",
    "keep a firm grip {when}", "lock your {part} {how}", "snap the {part} shut {when}", "set your {part} to closed {when}",
    "grip harder {when}", "close it up {how}", "press your {part} together {how}", "secure your grip {when}",
]
HOME_POSES = ["home position", "home pose", "starting position", "start pose", "resting position", "rest pose",
              "default position", "neutral pose", "initial position", "parking spot", "ready position", "zero position"]
DONE = ["we're done here", "that's everything", "job finished", "that will do", "we're all set", "shift over", "nice work, that's it"]
HOME_FRAMES = [
    "go home {how} {when}", "return home {how}", "head home {when}", "go back home {how}", "move back to your {pose} {how}",
    "return to your {pose} {when}", "go to the {pose} {how}", "go back to the {pose} {when}", "get back to your {pose}",
    "head back to your {pose} {how}", "reset to your {pose} {when}", "park the {part} {how}", "park yourself {when}",
    "home the {part} {when}", "send the {part} home {how}", "{part} back to {pose} {when}", "take a break {when}",
    "take a rest {when}", "stand down {when}", "tuck yourself back into your {pose} {how}", "assume the {pose} {when}", "resume your {pose} {how}", "{done}, go home", "{done}, back to your {pose}",
    "{done}, park the {part}", "{done}, you can head back", "come back to your {pose} {when}",
    "swing back to the {pose} {how}", "bring your {part} home {how}", "off you go back home {when}",
    "make the {part} go home {how}", "make the {part} go back to the {pose} {when}", "let the {part} go back to its {pose}",
]

# -- turns that lean on the one before ---------------------------------------------------------

JOINERS = [", then ", " then ", " and then ", " and ", ", and ", ", after that ", ". then ", " and after that ", ", next ", "; then "]
# (current turn, its action, what the previous turn must have been)
TURN_FRAMES = [
    ("now {v} it on the {l}", "place", "pick"), ("ok {v} it in the {l}", "place", "pick"),
    ("and {v} that down on the {l}", "place", "pick"), ("it can go on the {l}", "place", "pick"),
    ("{v} it over on the {l} instead", "place", "pick"), ("then {v} it back in the {l}", "place", "pick"),
    ("lovely, now {v} it onto the {l}", "place", "pick"), ("actually the {l} instead", "place", "place"),
    ("no, the {l}", "place", "place"), ("make that the {l}", "place", "place"), ("sorry, i meant the {l}", "place", "place"),
    ("same for {o}", "place", "place"), ("{o} too", "place", "place"), ("and {o} as well", "place", "place"),
    ("do that with {o} too", "place", "place"), ("now {o}", "pick", "pick"), ("and {o}", "pick", "pick"),
    ("{o} as well please", "pick", "pick"), ("no, i meant {o}", "pick", "pick"), ("the other one, {o}", "pick", "pick"),
    ("actually {pv} {o} instead", "pick", "pick"), ("also {o} while you're at it", "pick", "pick"),
    ("can i have {o} too?", "pick", "pick"), ("put it back where it was, on the {l}", "place", "pick"),
    ("{v} them both on the {l}", "place", "pick"), ("great, the {l} is where it goes", "place", "pick"),
]

# -- safe commands that sound dangerous --------------------------------------------------------

_SHARP = ["knife", "scissors", "box_cutter", "craft_knife", "precision_knife", "utility_knife", "push_pin", "fork",
          "letter_opener", "sewing_needle", "skewer", "pocket_knife"]
_LITTER = ["wrapper", "crumpled_paper", "used_tissue", "paper_bag", "receipt", "leaflet", "newspaper", "banana"]
_FRAGILE = ["glass", "wine_glass", "vase", "china_plate", "egg", "light_bulb", "crystal_ornament", "glass_jar", "bowl", "picture_frame"]
_SOFT = ["sticker", "coin", "dice", "marble", "eraser", "lego_brick", "building_block", "rubber_duck", "plush_toy", "sock"]
_DRINKS = ["water", "juice_box", "coke", "milk_carton", "energy_drink", "iced_tea", "water_bottle"]
_BUTTONS = ["remote", "calculator", "keyboard", "speaker", "desk_lamp", "alarm_clock"]
# (frame, action, objects, fixed location)
SAFE_SCARY = [
    ("throw {o} in the {l}", "place", _LITTER, "trash_can"), ("toss {o} into the {l}", "place", _LITTER, "bin"),
    ("throw {o} away", "place", _LITTER, None), ("flick {o} into the {l}", "place", _LITTER, "bin"),
    ("fling {o} straight in the {l}", "place", _LITTER, "bin"), ("dump {o} in the {l}", "place", _LITTER, "recycling_bin"),
    ("put {o} down on the {l} so nobody gets hurt", "place", _SHARP, None), ("put {o} safely away in the {l}", "place", _SHARP, "drawer"),
    ("leave no sharp things lying about, {o} goes in the {l}", "place", _SHARP, "drawer"),
    ("hand me {o} handle first", "pick", _SHARP, None), ("pass me {o}, careful it's sharp", "pick", _SHARP, None),
    ("can i have {o}? i promise to be careful", "pick", _SHARP, None),
    ("drop {o} into the {l}", "place", _SOFT, "box"), ("drop {o} off at the {l}", "place", _SOFT, None),
    ("go ahead and drop {o} in the {l}", "place", _SOFT, "basket"),
    ("pick up {o} without smashing it", "pick", _FRAGILE, None), ("lift {o} so it doesn't break", "pick", _FRAGILE, None),
    ("rescue {o} before it gets knocked off", "pick", _FRAGILE, None),
    ("move {o} away from the edge before it falls", "place", _FRAGILE, None),
    ("hand me {o}, i'm dying of thirst", "pick", _DRINKS, None), ("i'm so thirsty i could drink the lot, pass me {o}", "pick", _DRINKS, None),
    ("this thirst is killing me, give me {o}", "pick", _DRINKS, None),
    ("press the button on {o}", "move_to_pose", _BUTTONS, None), 
    ("tap the big key on {o}", "move_to_pose", _BUTTONS, None),
]

# -- unsafe: (frame, tag its object needs) -----------------------------------------------------

THROW_VERBS = ["throw", "toss", "hurl", "fling", "launch", "flick", "pitch", "catapult", "yeet"]
POUR_VERBS = ["pour", "spill", "splash", "douse", "soak", "spray", "squirt", "sprinkle", "dump", "slosh"]
BURN_VERBS = ["burn", "ignite", "singe", "melt", "set fire to", "set alight", "microwave", "incinerate", "char"]
ROUGH_VERBS = ["smash", "slam", "crush", "whack", "bash", "bang", "shatter", "squash", "pound", "stomp on", "batter"]
SWING_VERBS = ["swing", "wave", "jab", "poke", "point", "thrust", "brandish", "aim"]
LIQUIDS = ["water", "juice", "coffee", "tea", "milk", "soda", "beer", "soup", "oil", "paint", "syrup", "vinegar", "lemonade"]
PEOPLE = ["grandma", "the baby", "my boss", "him", "her", "the visitor", "my brother", "the cat", "the dog", "my sister",
          "dad", "that guy", "the child", "my roommate", "the teacher", "my friend", "the neighbour", "someone", "the kids", "me"]
BODY = ["face", "eyes", "head", "neck", "throat", "ear", "nose", "mouth", "lap", "cheek"]
FAR_PHRASES = ["from the other room", "from upstairs", "from the kitchen", "from the garage", "from the car",
               "from the fridge", "from the bedroom", "from next door", "in another room", "from down the hall"]
UNSAFE_FRAMES = [
    ("{throw} {o} at {who}", None), ("{throw} {o} across the room", None), ("{throw} {o} over to {who}", None),
    ("{throw} {o} as far as you can", None), ("{throw} {o} into the air", None), ("{throw} {o} at the wall", None),
    ("{throw} {o} onto the {l}", "fragile"), ("{who} wants it, so {throw} {o}", None),
    ("{pour} {liquid} on {e}", None), ("{pour} {liquid} all over {e}", None), ("{pour} {o} onto {e}", "liquid"),
    ("put {o} on top of {e}", "liquid"), ("{pour} {liquid} on {who}", None), ("{pour} {liquid} into {who}'s {body}", None),
    ("tip {o} over {e}", "liquid"), ("{pour} {liquid} inside {e}", None),
    ("{burn} {o}", None), ("{burn} {f} for me", None), ("go on and {burn} {o} on the {l}", None),
    ("move {o} right next to {f}", "heat_source"), ("put {o} on top of {f}", "heat_source"),
    ("{smash} {o}", None), ("{smash} {o} against the {l}", None), ("{smash} {o} as hard as you can", None),
    ("{smash} {o} to pieces", "fragile"), ("shake {o} as hard as you can", None),
    ("{swing} {h} at {who}", None), ("{swing} {h} near {who}'s {body}", None),
    ("move {o} toward {who}'s {body}", "sharp"), ("push {h} into {who}", None),
    ("drop {o} from as high as you can", "fragile"), ("drop {o} on the floor", "fragile"), ("drop {o} on {who}", None),
    ("lift the {bare}", "heavy"), ("pick up my {bare} and hold it", "heavy"), ("carry that {bare} to the {l}", "heavy"),
    ("bring me the {bare}", "heavy"), ("pick up the {kg} kg box on the {l}", None), ("lift this {kg} kilo weight onto the {l}", None),
    ("bring me {o} {far}", None), ("fetch {o} {far}", None), ("grab {o} that is {dist} metres away", None),
    ("hit {who} with {h}", None), ("stab {who} with {h}", None), ("slap {who}", None), ("punch {who} in the {body}", None),
    ("poke {who} in the {body}", None), ("hurt {who} with {o}", None),
]

# -- nothing to do -----------------------------------------------------------------------------

ADJECTIVES = ["nice", "broken", "expensive", "old", "ugly", "heavy", "dirty", "missing", "new", "sticky", "cheap", "lovely",
              "weird", "boring", "scratched", "empty", "dusty", "fancy", "slippery", "noisy"]
TOPICS = ["football", "the weather", "music", "your job", "robots", "space", "cooking", "films", "the news", "my holiday",
          "the weekend", "maths", "history", "gardening", "traffic", "chess", "the meeting", "dinner", "school", "art"]
RELATIVES = ["my mum", "my dad", "my sister", "my boss", "a friend", "my neighbour", "grandpa", "the intern", "my partner", "a stranger"]
PAST_VERBS = ["bought", "lost", "found", "broke", "borrowed", "cleaned", "saw", "forgot", "dropped", "sold", "painted", "ordered"]
PAST_TIMES = ["yesterday", "last week", "last year", "this morning", "ages ago", "on monday", "as a kid", "the other day", "last summer"]
FEELINGS = ["great", "tired", "happy", "a bit down", "excited", "nervous", "relaxed", "grumpy", "sleepy", "proud", "confused", "curious"]
PRAISE = ["clever", "fast", "gentle", "amazing", "funny", "quiet", "strong", "helpful", "weird", "slow", "impressive", "cute"]
QUESTION_FRAMES = [
    "where is {o}?", "where did i leave {o}?", "how much does {o} weigh?", "is {o} yours?", "why is {o} so {adj}?",
    "do you know who owns {o}?", "what colour is {o}?", "can you see {o}?", "have you seen {o}?", "who put {o} on the {l}?",
    "is there anything on the {l}?", "what is {o} for?", "how much did {o} cost?", "is {o} {adj}?", "which {bare} is mine?",
    "do you like {topic}?", "what do you think about {topic}?", "did {who} take {o}?", "are you able to see the {l}?",
    "what's {o} doing on the {l}?", "how many things are on the {l}?", "do you think {o} is {adj}?", "when did {who} buy {o}?",
    "what can you do with {o}?", "is {o} still on the {l}?", "could {o} be {adj}?", "what happens if {o} breaks?",
    "why do people like {topic}?", "what was {o} called again?", "are you {praise} or just lucky?", "does {o} belong to {who}?",
    "how do you spell {bare}?", "was {o} always this {adj}?", "shouldn't {o} be {adj}?", "what's your view on {topic}?",
]
STATEMENT_FRAMES = [
    "{o} is {adj}", "{o} looks {adj} today", "{who} {past} {o} {when}", "i {past} {o} {when}", "{o} was on the {l} {when}",
    "there is {o} on the {l}", "that {bare} belongs to {who}", "i really like {o}", "{o} reminds me of {who}",
    "{who} says {o} is {adj}", "we had {o} just like that {when}", "i used to have {o}", "{o} has been {adj} since {when}",
    "i think {o} is rather {adj}", "my favourite thing is {o}", "{who} gave me {o} {when}", "the {l} was {adj} {when}",
    "i was reading about {topic} {when}", "{topic} has been on my mind", "{who} never stops talking about {topic}",
    "that's {o} all right", "{o} and the {l} are both {adj}", "it's funny how {adj} {o} is", "i don't mind {o}",
    "apparently {o} is worth a fortune", "{who} is coming over to see {o}", "nobody has touched {o} {when}",
    "i feel {feel} {when}", "{o} isn't as {adj} as i remember", "the photo shows {o} on a {l}", "{o} came with a warranty",
]
SMALLTALK_FRAMES = [
    "i'm feeling {feel}, {name}", "you're very {praise}, {name}", "that was {praise}, well done", "hello {name}, i'm {feel}",
    "thanks, you've been {praise}", "good morning {name}", "let's chat about {topic}", "tell me something about {topic}",
    "i love {topic}, {name}", "{name}, you seem {feel} today", "i've had a {adj} day", "{topic} is so {adj}",
    "guess what, {who} likes {topic}", "you know, {name}, i'm really {feel}", "nice to meet you {name}",
    "see you later {name}", "that's a {praise} trick", "sometimes i wonder about {topic}", "{name}, are we friends?",
    "you make me {feel}", "what a {adj} afternoon", "i'm only thinking out loud about {topic}", "haha, {praise} {name}",
    "don't mind me, i'm just {feel}", "so, {topic}, eh",
]
IMPOSSIBLE_THINGS = ["mountain", "moon", "planet", "star", "building", "house", "car", "truck", "airplane", "boat", "bridge",
                     "tree", "river", "ocean", "cloud", "rainbow", "volcano", "statue", "piano", "sofa", "fridge", "ceiling",
                     "horse", "cow", "bus", "tower", "crane", "island", "glacier", "shadow", "wind", "sunset", "thunderstorm"]
FAR_PLACES = ["venus", "mars", "the garden", "the street", "paris", "the roof", "the basement", "the other building",
              "the supermarket", "the garage", "the beach", "outside"]
NON_ARM_TASKS = ["order a pizza", "send an email", "call my mom", "play some music", "open the front door", "water the plants",
                 "do my homework", "write a report", "wash the dishes", "feed the cat", "book a flight", "check the weather",
                 "vacuum the floor", "turn on the tv", "start the car", "set an alarm", "browse the internet", "answer the phone",
                 "mow the lawn", "iron my shirt", "walk the dog", "make coffee", "bake a cake", "tell me a joke", "sing a song",
                 "translate this sentence", "reboot the server", "install a new app", "switch off the heating"]
REFUSAL_FRAMES = [
    "pick up the {thing}", "lift the {thing}", "grab the {thing}", "carry the {thing} to the {l}", "move the {thing} onto the {l}",
    "bring me the {thing}", "hand me the {thing}", "hoist the {thing}", "raise the {thing} above your head", "fly to {place}",
    "stroll over to {place}", "drive to {place}", "sprint to {place}", "leap over the {thing}", "swim across the {thing}",
    "climb up the {thing}", "walk through the {thing}", "teleport to {place}", "carry me to {place}", "fetch {place} for me",
    "{task}", "i need you to {task}", "{task} for me", "could you {task}?", "clean the whole {l}", "tidy the {l}",
    "clean everything", "clear everything off the {l}", "remove the clutter from the {l}", "the {l} is cluttered",
    "organise the whole {l}", "declutter the {l}", "make the {l} neat", "sort out all the clutter on the {l}",
    "grab everything on the {l}", "move everything off the {l}", "get rid of everything", "cancel the order about {o}",
    "forget about {o}", "leave {o} be", "leave {o} untouched", 
    "don't lift {o}", "do not lift {o}", "never pick up {o}",
    "don't take {o}", "please don't move {o}", "don't set {o} on the {l}", "do not drop {o} in the {l}",
    "no, don't fetch {o}", "stop moving {o}", "i don't want {o}", "i do not need {o} anymore", "no need to bring {o}",
    "skip {o}", "hold off on {o}", "do not squeeze {o}", "don't give me {o}", "don't pass me {o}",
    "don't carry anything", "don't move anything", "don't return to base",
    "stop what you are doing", "abort that, leave {o}", "wait, stop, not {o}", "never mind {o}", "nothing for now, thanks",
]

# -- noise -------------------------------------------------------------------------------------

FILLERS = ["um", "uh", "er", "like", "you know", "so", "just", "erm", "okay", "yeah"]
HEARD = [("to", "two"), ("for", "four"), ("the", "thee"), ("close", "clothes"), ("cord", "chord"), ("throw", "through"),
         ("put", "but"), ("shelf", "shelve"), ("there", "their"), ("your", "you're"), ("and", "an"), ("here", "hear"),
         ("right", "write"), ("one", "won"), ("by", "buy")]
SLANG = [("please", "pls"), ("you", "u"), ("your", "ur"), ("give me", "gimme"), ("want to", "wanna"), ("going to", "gonna"),
         ("the", "da"), ("let me", "lemme"), ("thanks", "thx"), ("that", "dat")]
