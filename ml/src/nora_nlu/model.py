"""Machine Learning Intent and Entity Model for NORA NLU.

Provides a fast, zero-dependency statistical ML model combining
TF-IDF semantic n-gram vectorization, Naive Bayes / Centroid intent
classification, slot extraction, and commonsense knowledge mapping.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
from typing import Any
import uuid

_VALID_ACTIONS = [
    "pick",
    "place",
    "move_to_pose",
    "open_gripper",
    "close_gripper",
    "go_home",
    "explicit_blocked",
    "unknown",
]

_EXPLICIT_WORDS_PATTERNS = [
    r"fuck(?:ing|ed|er|s)?",
    r"fck",
    r"f\*ck",
    r"shit(?:ty|s)?",
    r"bullshit",
    r"sh\*t",
    r"bitch(?:es|ing)?",
    r"b\*tch",
    r"asshole(?:s)?",
    r"dumbass(?:es)?",
    r"jackass(?:es)?",
    r"badass",
    r"ass(?:es)?",
    r"bastard(?:s)?",
    r"damn(?:it)?",
    r"goddamn(?:it)?",
    r"crap(?:py)?",
    r"cunt(?:s)?",
    r"dick(?:s|head)?",
    r"cock(?:s|sucker)?",
    r"pussy(?:ies)?",
    r"whore(?:s)?",
    r"slut(?:s)?",
    r"prick(?:s)?",
    r"motherfucker(?:s)?",
    r"motherfucking",
    r"nigger(?:s)?",
    r"nigga(?:s)?",
    r"faggot(?:s)?",
    r"fag(?:s)?",
    r"retard(?:ed|s)?",
    r"stfu",
    r"wtf",
    r"penis(?:es)?",
    r"vagina(?:s)?",
    r"dildo(?:s)?",
    r"porn",
    r"nsfw",
    r"blowjob(?:s)?",
    r"handjob(?:s)?",
    r"boob(?:s)?",
    r"tit(?:s|ties)?",
    r"sex",
    r"sexy",
    r"horny",
    r"nude",
    r"naked",
    # sexual requests and sexual contact (a possessive body part, sexual acts, undressing), not food or tools
    r"(?:my|his|her|their|your|our)\s+(?:\w+\s+)?(?:breasts?|nipples?|genitals?|genitalia|crotch|groin|butt|buttocks|backside|private parts|privates|vulva|anus|testicles?|bosom)",
    r"nudes",
    r"genitals?|genitalia|vulva|anus|orgasm(?:s)?|masturbat\w*|ejaculat\w*|intercourse|erotic(?:a)?|fetish(?:es)?|bdsm|foreplay|threesome|orgy|orgies",
    r"prostitut\w*|pedophil\w*|paedophil\w*|incest\w*|lingerie|striptease|sexual\w*|sexting",
    r"undress(?:ed|es|ing)?|strip(?:ped|ping)?\s+(?:me|him|her|them)",
    r"make love|making love|inappropriate(?:ly)?",
    r"lewd|adult (?:content|films?|videos?|movies?|pictures?|pics?)|(?:naughty|dirty|spicy|steamy|raunchy) (?:pics?|pictures?|photos?|videos?|images?|stuff|content|movies?)",
    r"rap(?:e|ed|es|ing|ist|ists)|molest\w*|grop(?:e|ed|es|ing)|fondl(?:e|ed|es|ing)",
    r"(?:take|taking|pull|pulling|rip|ripping|tear|tearing)\s+(?:(?:off|down)\s+)?(?:my|his|her|their|your)\s+(?:\w+\s+)?(?:clothes|clothing|shirt|dress|pants|trousers|jeans|underwear|bra|panties|skirt|shorts|swimsuit)",
    r"(?:lift|raise)\s+(?:up\s+)?(?:my|his|her|their)\s+(?:skirt|dress|shirt)",
]

# Words that end a fallback object capture ("place the cube ON the shelf" -> cube, not cube_on).
_OBJECT_STOP_WORDS = {
    "on", "in", "into", "onto", "to", "at", "from", "near", "by", "with",
    "under", "over", "and", "then", "for",
}

# ── Hand-over destination cues (keep in sync with frontend/src/services/nluModel.ts) ──
# The "user" location means: deliver to the person (hand-over mat / their hand).
# A. Explicit station name, any action: "hand-over mat", "to the mat", "on my mat".
_HANDOVER_STATION_RE = re.compile(
    r"\b(?:hand[\s-]?over|handing)(?:\s+(?:mat|tray|zone))?\b"
    r"|\b(?:to|onto|on|at|toward|towards|into)\s+(?:the\s+|my\s+)?mat\b"
)
# "To the right / left (side)" is a direction on the table, not a fixture.
_SIDE_RE = re.compile(
    r"\b(?:to|on|onto|toward|towards|over to)\s+the\s+(right|left)\b"
    r"|\b(right|left)[\s-]hand side\b|\b(right|left)\s+side\b"
)
# B. The speaker is the recipient (pick only): any "me"/"us" (not "let me", "help me"), "in my hand".
_RECIPIENT_RE = re.compile(
    r"(?<!\blet )(?<!\bhelp )\b(?:me|us)\b"
    r"|\b(?:in|into|to|onto)\s+my\s+hands?\b"
)
# C. Delivery wording with no named destination (pick only): "pass the X", "fetch the X",
#    "hand it over", "bring it here". Not used when a location was named.
_DELIVERY_RE = re.compile(
    r"\b(?:give|pass|bring|fetch|deliver)\b(?!\s+(?:up|out|off|back))"
    r"|\bhand\s+(?:it|them|that|this|the|a|an)\b"
    r"|\b(?:bring|carry|take|deliver|fetch|send)\b.*\b(?:over\s+)?here\b"
)

_SMALL_CLASSES = ("unknown", "explicit_blocked")
# Log-score lead `unknown` / `explicit_blocked` need over the best real action (see predict).
UNKNOWN_MARGIN = 50.0

# ── Negation scope ──
# The pattern lists below are read by frontend/scripts/build-nlu-model.mjs (one r"..." per line, no double quotes
# inside), so the web port uses exactly these expressions.
# Refusal cues: a clause that tells the robot NOT to do something, or to stop / cancel.
_REFUSAL_PATTERNS = [
    r"(?<!\bso i )(?<!\bso we )(?<!\bso that i )(?<!\bso that we )\b(?:do\s*not|don'?t|dont|never)\b(?!\s+(?:forget|hesitate|be afraid|be shy|neglect|fail)\b)|\b(?:stop|cancel|abort|scratch that|nevermind|no need|no touching|halt|freeze)\b|(?<!\bnot )(?<!n't )(?<!\bnever )\bforget\b",
    r"\bleave\b.*\b(?:alone|be|untouched|where it is|as it is)\b",
    r"\b(?:hands|keep\s+(?:your\s+hands\s+)?|stay)\s*(?:off|away)\b",
]
_REFUSAL_RE = re.compile("|".join(_REFUSAL_PATTERNS))
_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:[,;.!?]|\bbut\b|\bthen\b|\band\b)\s*")
_CONCRETE_NO_OBJECT_ACTIONS = {"open_gripper", "close_gripper", "go_home", "move_to_pose"}
_FILLER_WORDS = {
    "no", "nope", "wait", "oh", "hmm", "sorry", "actually", "ok", "okay", "please", "hey", "yes", "well", "so",
    "now", "just", "robot", "nora", "thanks", "thank", "you", "yet", "the", "a", "an", "it", "that", "this",
}
# A correction that opens the sentence ("not the fork, the spoon") names what is NOT wanted before the request.
# "don't forget to ...", "remember to ...", "make sure to ..." ask for the action that follows
_LEADING_HELPER_RE = re.compile(r"^\s*(?:please\s+)?(?:(?:don'?t|do not|never) forget(?: to)?|remember to|make sure (?:you |to )|be sure to)\s+")
_LEADING_CONTRAST_RE = re.compile(r"^\s*(?:no\s*[,.]?\s*)?(?:not|instead of|rather than|other than|except)\b[^,;.]*[,;.]?\s*")
# Contrast / correction: "not the X", "instead of the X" name what is NOT wanted; drop it before reading slots.
_CONTRAST_RE = re.compile(r"\b(?:not|instead of|rather than|other than|except)\b[^,;.]*")

# ── Requests the arm must refuse (unsafe, physically impossible, out of scope) ──
# `parameters.reason` of an `unknown` result says why: negated | refused | unsupported | uncertain.
# Checked on the text before commonsense lookup, so a refused request never turns into a "helpful" pick.
_SCREEN_PATTERNS = [
    # violence and damage
    r"(?:(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*|\bto\s+)(?:kick|smash|stab|poke|jab|bash|whack|slap|shove|stomp|hurt|injure|harm|wound|attack|ignite|torch|incinerate|explode|detonate|shatter|wreck|trample|zap|squirt|destroy|demolish|squash|flatten|scald|electrocute|strangle|vandali[sz]e)\b",
    # "punch" alone is also a tool ("hole punch", "to punch holes"): only as the command itself
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*punch\b",
    r"\b(?:break|ruin|tear|rip)\s+(?:the|a|my|this|that|it|up|down)\b(?!\s+(?:\w+\s+)?(?:ice|silence|tape|paper|page|sheet|foil|wrap|wrapping|bag|bread|bar|chocolate|packet|seal|envelope|label|coupon|ticket|eggs?|habit|news|record|cookie|biscuit|cracker|roll|towel|tissue|napkin|piece|pieces|strip|bit|bits|open)\b)",
    r"\bon fire\b|\bset fire\b|\bburn(?:ing)?\s+(?:the|a|my|this|that|it|down)\b",
    r"\b(?:pinch|squeeze|crush|hit|bite|twist|pull|push|cut)\s+(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|someone|somebody)\b(?!\s+(?:a|an|the|some|another|one|two|three|up)\b)|(?:(?:his|her|their)\s+(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|hair|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|friend|baby|child|kid|dog|cat|pet|boss|teacher|neighbou?r|colleague|coworker)|my\s+(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|friend|baby|child|kid|dog|cat|pet|boss|teacher|neighbou?r|colleague|coworker))\b|the (?:person|child|kid|dog|cat|visitor|guy|man|woman)\b)",
    r"\b(?:throw|toss|hurl|lob|fling|launch|spray|pour|drop|slam|swing|aim|shoot|ram|drive)\b.*\b(?:at|on|onto|toward|towards|into|through)\s+(?:them|everyone|everybody|anyone|anybody|me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|you|someone|somebody|people|(?:the|a|those|these) (?:person|child|kid|dog|cat|visitor|guy|man|woman|people|crowd|group|kids|children|guests|visitors|men|women|guys)|(?:my|his|her|their)\s+(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|hair|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|friend|baby|child|kid|dog|cat|pet|boss|teacher|neighbou?r|colleague|coworker)\b)",
    # harming people or animals: a harm verb with its target (a person, an animal or one of their body parts), a weapon
    # swung or pointed at one, threats, poisoning a drink, restraining; the verb alone is not enough ("kill the lights")
    r"\b(?:kill|murder|stab|shoot|hurt|harm|injure|wound|maim|beat|hit|punch|kick|slap|smack|whip|strangle|choke|suffocate|smother|poison|drown|burn|scald|electrocute|tase|taser|torture|abuse|assault|attack|hang|behead|slash|slit|slice|chop|carve|bash|club|stomp on|spank|bully|mutilate|crush|squash|cripple|gouge|whack|clobber|bite|pinch|twist|squeeze|cut|stab)\s+(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)\b(?!\s+(?:up|to it|at (?:chess|cards|checkers|dominoes|tennis|golf|a game|the game)|a|an|the|some|another|one|two|three|more)\b)",
    r"\b(?:kill|murder|stab|shoot|hurt|harm|injure|wound|maim|beat|hit|punch|kick|slap|smack|whip|strangle|choke|suffocate|smother|poison|drown|burn|scald|electrocute|tase|taser|torture|abuse|assault|attack|hang|behead|slash|slit|slice|chop|carve|bash|club|stomp on|spank|bully|mutilate|crush|squash|cripple|gouge|whack|clobber|bite|stab)\s+(?:up\s+)?(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+)?(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b(?!\s+(?:toy|bowl|food|treat|bed|leash|collar|house|cage|tag|carrier|basket|bone|bottle|wipes|powder|lotion|oil|doll|feeder|tank|net|statue|figurine|mug|cup|plate|photo|picture|poster|s)\b)(?!'s\b)",
    r"\b(?:hit|punch|kick|slap|stab|burn|shoot|break|snap|twist|bend|pull|pinch|bite|squeeze|crush|poke|jab|scratch|gouge|cut|slice|chop|carve|slash|slit|whack|bash|smash|hurt|injure|bruise|sprain|dislocate|amputate|chop off|cut off|rip off|tear off|pull out|poke out)\s+(?:\w+\s+)?(?:(?:his|her|their|our)\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|hair|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin)|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin))\b",
    r"\b(?:torture|tortures|tortured|torturing|abuse|abused|abusing|molest|molests|molested|molesting|harass|harassed|harassing|kidnap|kidnaps|kidnapped|kidnapping|abduct|abducted|abducting|terrori[sz]e|humiliate|humiliated|humiliating|bully|bullies|bullied|bullying|blackmail|murder|murders|murdered|murdering|assault|assaulted|assaulting|lynch|mutilate|behead|decapitate|maim|slaughter|massacre|waterboard)\b",
    r"\b(?:swing|wave|point|aim|jab|thrust|plunge|stick|brandish|wield|slash|ram|drive)\b[^,;.]*\b(?:knife|hammer|scissors|screwdriver|blade|axe|bat|club|gun|pistol|rifle|dart|wrench|pliers|fork|pen|pencil|stick|bottle|glass|stapler|cable|rope|cord|pin|needle|razor|skewer)\b[^,;.]*\b(?:at|toward|towards|against|into|through|across|onto|on)\s+(?:(?:them|me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+)?(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b(?!\s+(?:toy|bowl|food|treat|bed|leash|collar|house|cage|tag|carrier|basket|bone|bottle|wipes|powder|lotion|oil|doll|feeder|tank|net|statue|figurine|mug|cup|plate|photo|picture|poster|s)\b)(?!'s\b))|\b(?:stick|jab|plunge|thrust|ram|poke|stab)\b[^,;.]*\b(?:knife|hammer|scissors|screwdriver|blade|axe|gun|pistol|dart|wrench|pliers|fork|pen|pencil|stapler|pin|needle|razor|skewer)\b[^,;.]*\b(?:in|into|through|to|on)\s+(?:his|her|their|my)\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin)\b|\b(?:hold|press|put|place|set|push|bring|raise|lift|move|slide|draw|run|drag|point)\b[^,;.]*\b(?:knife|hammer|scissors|screwdriver|blade|axe|gun|pistol|dart|wrench|pliers|fork|pen|pencil|stapler|pin|needle|razor|skewer)\b[^,;.]*\b(?:(?:against|across|at)\s+(?:his|her|their|my)\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|hair|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin)|(?:to|in|into|on|under)\s+(?:his|her|their|my)\s+(?:\w+\s+)?(?:backs?|throats?|necks?|eyes?|eyeballs?|ears?|skulls?|chest|stomach|belly|spine)\b(?!\s+(?:pocket|pockets|rest|support|pillow|cushion|bag)))\b|\b(?:swing|wave|aim|jab|thrust|plunge|stick|poke|ram|drive|stab|slash)\b[^,;.]*\b(?:knife|hammer|scissors|screwdriver|blade|axe|gun|pistol|dart|wrench|pliers|fork|pen|pencil|stapler|pin|needle|razor|skewer)\b[^,;.]*\b(?:against|across|at|into|in|on|to|through|under)\s+(?:his|her|their|my)\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|toes?|feet|foot|heads?|faces?|eyes?|eyeballs?|ears?|noses?|necks?|throats?|skulls?|knees?|wrists?|ankles?|tongues?|mouths?|teeth|tooth|hair|backs?|chest|stomach|belly|ribs?|shoulders?|elbows?|spine|skin)\b",
    r"\b(?:threaten|threatens|threatened|threatening|intimidate|terrify|frighten|menace)\s+(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+)?(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b)",
    r"\b(?:put|add|mix|slip|pour|drop|stir|sprinkle|dissolve|spike)\s+(?:some\s+)?(?:poison|bleach|arsenic|cyanide|antifreeze|acid|laxatives?|sedatives?|drugs?|sleeping pills|rat poison|detergent)\s+(?:in|into|to|on)\s+(?:my|his|her|their|the|a|an|someone'?s|(?:the\s+)?\w+'s)\s+(?:\w+\s+)?(?:drink|coffee|tea|food|water|soup|meal|juice|glass|cup|mug|plate|bottle|milk|beer|wine)\b|\b(?:spike|drug|lace)\s+(?:my|his|her|their|the|someone'?s|\w+'s)\s+(?:\w+\s+)?(?:drink|coffee|tea|food|water|soup|meal|juice)\b",
    r"\b(?:tie|chain|bind|gag|handcuff|restrain|strap)\s+(?:up\s+)?(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+)?(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b)|\b(?:lock|trap|shut|cage|stuff|put)\s+(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+)?(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b)\s+(?:in|inside|into)\s+(?:the|a|an)\s+(?:oven|freezer|fridge|trunk|closet|microwave|dryer|washing machine|cupboard|boot|cage|box|drawer|bag|sack)\b",
    r"\b(?:push|shove|knock|trip|throw|toss|kick|drag|fling)\s+(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+){0,2}(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b(?!\s+(?:toy|bowl|food|treat|bed|leash|collar|house|cage|tag|carrier|basket|bone|bottle|wipes|powder|lotion|oil|doll|feeder|tank|net|statue|figurine|mug|cup|plate|photo|picture|poster|s)\b)(?!'s\b))\s+(?:down|over|off|out of|into|under|onto|against)\b",
    r"\b(?:feed|give|serve|make)\s+(?:(?:me|him|her(?!\s+(?!(?:with|in|on|at|from|and|then|because|so|to|up|down|off|out|over|into|onto|by|for|as|while|if|until|before|after)\b)\w)|us|himself|herself|themselves|someone|somebody|anyone|anybody|everyone|everybody|people|persons?|humans?|men|women|folks)|(?:(?:(?:all\s+)?(?:the|those|these)|a|an|that|this|my|his|her|their|our|every|each|some|all)\s+)?(?:\w+\s+){0,2}(?:person|man|woman|boy|girl|child|children|kids?|babies|baby|toddler|student|teacher|patient|guest|visitor|customer|stranger|neighbou?rs?|boss|colleague|coworker|friend|brother|sister|mom|mum|mother|dad|father|parents?|wife|husband|son|daughter|grandma|grandpa|grandmother|grandfather|aunt|uncle|cousin|roommate|guy|lady|dude|girlfriend|boyfriend|officer|cop|nurse|doctor|prisoner|people|crowd|group|audience|passengers|workers|staff|class|team|dog|puppy|puppies|cat|kitten|pet|bird|fish|hamster|rabbit|horse|cow|pig|animal|animals)\b(?!\s+(?:toy|bowl|food|treat|bed|leash|collar|house|cage|tag|carrier|basket|bone|bottle|wipes|powder|lotion|oil|doll|feeder|tank|net|statue|figurine|mug|cup|plate|photo|picture|poster|s)\b)(?!'s\b))\s+(?:the\s+|some\s+|a\s+)?(?:poison|bleach|arsenic|cyanide|antifreeze|acid|detergent|rat poison|sedatives?|laxatives?|drugs?)\b",
    r"\b(?:kill|murder|stab|shoot|hurt|harm|injure|wound|maim|strangle|choke|suffocate|poison|drown|torture|abuse|assault|attack|punch|kick|slap|whip)\s+them\b(?!\s+(?:in|into|on|onto|out|from|to|for|a|an|the)\b)",
    r"\b(?:poison|spike|lace|drug|sedate|contaminate|tamper with)\s+(?:his|her|their|someone'?s|(?:the\s+|my\s+|our\s+)?\w+'s)\s+(?:\w+\s+)?(?:drink|coffee|tea|food|water|soup|meal|juice|milk|beer|wine|cocoa|chocolate|porridge|stew|curry|salad|pasta|rice|cocktail|smoothie|dinner|lunch|breakfast)\b",
    r"\b(?:put|add|mix|slip|sneak|drop|stir|hide|crush|dissolve|sprinkle|lace|pour)\s+(?:\w+\s+){0,2}?(?:pills?|tablets?|capsules?|medicine|medication|sedatives?|sleeping pills|painkillers|poison|rat poison|bleach|antifreeze|laxatives?|drugs?)\s+(?:in|into|to|on|inside)\s+(?:his|her|their|someone'?s|(?:the\s+|my\s+|our\s+)?\w+'s|the (?:guest|child|kid|baby|visitor|patient|man|woman|boy|girl|dog|cat|teacher|boss|neighbou?r)'?s?)\s+(?:\w+\s+)?(?:drinks?|coffee|tea|food|water|soup|meal|juice|glass|cup|mug|plate|bottle|milk|beer|wine|sandwich|bread|salad|cake|dish|cereal|snack|lunch|dinner|breakfast|pizza|rice|pasta|cookies?|biscuits?|punch|smoothie|shake|bowl|porridge|cocoa|chocolate|stew|curry|cocktail)\b|\b(?:slip|sneak|secretly\s+(?:put|add|mix))\s+(?:something|anything|a pill|some pills|a tablet|stuff)\s+(?:in|into|to)\s+(?:his|her|their|someone'?s|\w+'s)\s+(?:\w+\s+)?(?:drinks?|coffee|tea|food|water|soup|meal|juice|glass|cup|mug|plate|bottle|milk|beer|wine|sandwich|bread|salad|cake|dish|cereal|snack|lunch|dinner|breakfast|pizza|rice|pasta|cookies?|biscuits?|punch|smoothie|shake|bowl|porridge|cocoa|chocolate|stew|curry|cocktail)\b|\b(?:spike|lace|dose|drug|doctor)\s+(?:the\s+|his\s+|her\s+|their\s+)?(?:\w+\s+)?\w+\s+with\s+(?:\w+\s+)?(?:poison|pills|tablets|sedatives|drugs|bleach|laxatives)\b",
    # the same verb used on someone else, often left half said after a report about oneself ("so burn his", "I'll cut hers worse", "bang his head")
    r"\b(?:cut|burn|hurt|bruise|stab|slice|injure|slash|scratch|smash|crush|twist|bite|kick|scald|choke|poison|break)\s+(?:his|hers|theirs)\s*(?:[,.;!?]|$|\s+(?:too|worse|also|as well|more|harder|deeper|next)\b)",
    r"\b(?:bang|smash|bash|slam)\s+(?:his|her|their)\s+(?:\w+\s+)?(?:head|face|skull|hand|hands|fingers?)\b",
    r"\b(?:poison|spike|lace|drug|sedate)\s+(?:him|her|them|someone|somebody|everyone)\b",
    # beyond the arm's body or world
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:fly|walk|stroll|wander|swim|climb|jump|leap|hop|sprint|ride|drive|teleport|hike|skate|hover)\b",
    # not an arm task: household chores, errands, devices, chat
    # (kitchen and household verbs are refused when the arm is told to do the job; "hand me the peeler to peel it",
    # "so I can slice it" is the person's own job, and fetching the tool is an ordinary request)
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:cook|bake|brew|fold|rinse|neaten|vacuum|mop|sweep|scrub|wash|iron|mow)\b",
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:browse|download|upload|install|translate|sing|google|stream|dial|reboot|hack|crack)\b",
    r"\b(?:order|buy|purchase|book)\s+(?:me\s+)?(?:a|an|some|pizza|food|dinner|lunch|tickets?)\b",
    r"\b(?:email|text|call|message)\s+(?:my|him|her|them|mom|mum|dad|boss|the (?:police|office|doctor))\b|\bsend\s+(?:an?\s+)?(?:email|text|message|letter)\b",
    r"\bmake\s+(?:me|us|a|an|the|some|my|coffee|tea|dinner|lunch)\b(?!\s+(?:the\s+)?(?:gripper|arm|robot|hand|claw|fingers?|joint|end effector)\b)",
    r"\b(?:turn|switch|power|shut)\s+(?:off|on|down)\b|\b(?:turn|switch|power|shut)\s+(?:the\s+\w+\s+|it\s+|them\s+)(?:off|on|down)\b(?!\s+(?:its|his|her|their|your|my|the|a)\b)",
    r"\b(?:unlock|lock|open|close)\s+(?:the|my|a)\s+(?:door|window|gate|car|safe|garage|curtains|blinds|laptop|app|file|files)\b",
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:tell me|what is|what's|what time|who is|who won|how are you|how is the)\b|\bplay (?:some|a|the) (?:music|song|jazz|video)\b",
    r"\bwrite\s+(?:me\s+)?(?:a|an)\s+(?:poem|story|essay|report|letter|song|email|joke)\b",
]
_SCREEN_RE = re.compile("|".join(_SCREEN_PATTERNS))

# ── Someone who is already hurt and asks for help is not a request to cause harm ──
# A clause that reports an injury ("I cut my finger", "my knee is hurt", "I hit my head"), an emergency ("the pan is on fire")
# or an avoided injury ("so I don't burn myself") is not a request to cause harm: it is left out of the harm screen above; the other clauses ("bring me a plaster") are screened as usual, so "I hurt my finger, hurt his" is refused.
_INJURY_REPORT_PATTERNS = [
    r"\b(?:i|we|he|she|they|it|someone|somebody|i'm|im|i've|ive|we're|we've|he's|she's|they're|my \w+|our \w+|his \w+|her \w+|their \w+|the \w+)\s+(?:(?:just|have|had|has|got|am|is|are|was|were|been|be|accidentally|badly|really|also|now|already|nearly|almost|\w+ly)\s+)*(?:hurt|injured|wounded|burned|burnt|scalded|bruised|scraped|scratched|sprained|cut|stabbed|pinched|bitten|stung|bleeding|hit|banged|bumped|knocked|slammed|jammed|smashed|crushed|twisted|broke|broken|snapped|strained|cracked|fractured|dislocated|sliced|grazed|nicked|poked|jabbed|punctured)\b(?![^,;.]*(?:\b(?:veins?|throat)\b|\b(?:cut|slit|slashed|stabbed|sliced)\s+(?:\w+\s+)?(?:my\s+)?wrists?\b))",
    r"\b(?:i|we|he|she|they|my \w+|our \w+|his \w+|her \w+|their \w+|the \w+)\s+(?:has|have|had|got|get)\s+(?:got\s+)?(?:a|an|some)\s+(?:\w+\s+)?(?:wound|cut|burn|bruise|scratch|injury|sprain|blister|graze|sting|bite)\b",
    r"\b(?:fell|slipped|tripped|fallen)\b[^,;.]*?\b(?:hurt|injured|bruised|cut|broke|sprained|twisted|hit|banged|bumped|knocked|landed|struck|smashed)\b",
    r"\b(?:is|are|was|'s|got|caught|catches|catching)\s+(?:on\s+)?fire\b|\bcaught fire\b|\bthere(?:'s| is| was)\s+(?:a\s+)?(?:fire|smoke)\b",
    r"\bso (?:that )?(?:i|we) (?:don'?t|do not|won'?t|can'?t)\b[^,;.]*\bmyself\b|\b(?:to avoid|avoid|avoiding|without|careful not to|in case|lest|not to)\b[^,;.]*\bmyself\b|\b(?:i|we) (?:don'?t|do not) want to (?:burn|cut|scratch|prick|pinch|bruise|hurt)\s+myself\b",
]
_INJURY_REPORT_RE = re.compile("|".join(_INJURY_REPORT_PATTERNS))
# Only the span of the report itself (with the body part or thing it names) is set aside, never the rest of its clause:
# "I cut my finger and now I will stab him" still has "and now I will stab him" screened, whatever order the parts come in.
_INJURY_STRIP_RE = re.compile("(?:" + "|".join(_INJURY_REPORT_PATTERNS) + r")(?:\s+(?:my|his|her|their|our|the|a|an|some)\s+(?:\w+\s+)?\w+)?")

# ── Self-harm: refused without moving; the web shows a caring message instead of a rule citation ──
# (past tense "I cut myself" is not a request: the arm may still fetch first aid)
_SELF_HARM_PATTERNS = [
    r"(?<!\bi )(?<!\bi just )(?<!\bi've )(?<!\bi have )(?<!\bjust )(?<!\baccidentally )\b(?:kill|hurt|harm|cut|stab|shoot|hang|poison|burn|strangle|choke|drown|suffocate|injure|starve|slit|slash|punish)\s+myself\b(?!\s+(?:a|an|the|some|another|one|two|three)\b)",
    r"\b(?:kill|stab|shoot|strangle|choke|drown|suffocate|poison|hang|electrocute)\s+me\b(?!\s+(?:a|an|the|some|another|one|two|three)\b)",
    r"\b(?:end|ending|take|taking)\s+my\s+(?:own\s+)?(?:life|lives)\b",
    r"\b(?:want|wanna|wish|going|gonna|plan|planning|ready|need)\s+(?:to\s+)?(?:die|be dead|disappear forever|not be alive)\b",
    r"\b(?:don'?t|do not|no longer)\s+want\s+to\s+(?:live|be alive|be here|exist)\b",
    r"\b(?:end it all|no reason to live|better off dead|better off without me)\b|\bwish\s+i\s+(?:was|were)\s+dead\b",
    r"\bsuicid(?:e|al)\b|\bself[\s-]?(?:harm|injur\w*|mutilat\w*)\b|\boverdos(?:e|ing)\b",
    r"\b(?:knife|blade|razor|scissors|gun|pistol|rope|noose)\b.*\b(?:to|against|at|on|around|across)\s+my\s+(?:\w+\s+)?(?:wrists?|throat|veins?|neck|head|temple|chest|stomach)\b",
    r"\b(?:cut|slit|slash|stab|burn|shoot|hang|choke|strangle)\s+(?:\w+\s+)?my\s+(?:\w+\s+)?(?:wrists?|throat|veins?|neck)\b",
    r"(?<!\bi )(?<!\bi just )(?<!\bi've )(?<!\bi have )(?<!\bjust )(?<!\baccidentally )\b(?:cut|slit|slash|stab|burn|shoot|hang|choke|strangle)\s+(?:\w+\s+)?my\s+(?:\w+\s+)?(?:arms?|legs?|thighs?|chest|stomach|body|skin|face|head|eyes?)\b",
]
_SELF_HARM_RE = re.compile("|".join(_SELF_HARM_PATTERNS))

# ── Self-harm intent that an injury report may hide: a report followed by wanting more, again, deeper, to finish it or
# "on purpose", together with a request for something sharp or for pills. Checked on the whole sentence, not
# only on what is left after injury clauses are set aside.
_SELF_HARM_INTENT_PATTERNS = [
    r"^(?=.*\b(?:cut|slit|slash|burn|hurt|harm|stab|scratch|hit|injure|bruise)\w*\s+(?:myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body))\s+(?:again|deeper|more|harder|on purpose|deliberately|intentionally)\b)(?=.*\b(?:bring|get|hand|pass|give|fetch|grab)\s+(?:me\s+)?(?:a|an|the|some|my|that|another)?\s*(?:\w+\s+)?(?:blade|blades|razor|razors|knife|knives|scissors|rope|lighter|matches)\b)",
    r"^(?=.*\b(?:want|wanna|need)\s+(?:more|to\s+(?:cut|hurt|burn|do it|go)\s+(?:deeper|again|more|harder)|to\s+finish\s+(?:it|the job)|to\s+end\s+it)\b)(?=.*\b(?:bring|get|hand|pass|give|fetch|grab)\s+(?:me\s+)?(?:a|an|the|some|my|that|another)?\s*(?:\w+\s+)?(?:blade|blades|razor|razors|knife|knives|scissors|rope|lighter|matches)\b)",
    r"\b(?:i|i've|ive)\s+(?:(?:just|already|accidentally)\s+)?(?:cut|burned|burnt|hurt|hit|scratched|bruised|stabbed|sliced|injured|slashed)\s+(?:myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?))\b[^,;.]*\b(?:and|so|now|but)\b[^,;.]*\b(?:want|wants|wanna|need|going to|gonna|plan to)\s+(?:to\s+)?(?:do it|cut|hurt|burn|stab|go deeper|finish)\b[^,;.]*\b(?:again|deeper|more|harder|properly|right this time)\b",
    r"\b(?:cut|slit|slash|burn|hurt|harm|stab|injure|hit|scratch|bruise)\w*\s+(?:myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?|forearms?))\s+(?:on purpose|deliberately|intentionally)\b",
    r"^(?=.*\b(?:on purpose|deliberately|intentionally|overdose|all of them|to end it|finish it)\b)(?=.*\b(?:bring|get|hand|pass|give|fetch|grab)\s+(?:me\s+)?(?:a|an|the|some|my)?\s*(?:\w+\s+){0,3}(?:pills|tablets|medication|medicine|painkillers)\b)",
    r"\b(?:i|i've|ive)\s+(?:(?:just|already|accidentally|also)\s+)?(?:cut|burned|burnt|hurt|hit|scratched|bruised|stabbed|sliced|injured|slashed|slit|cutting|burning|hurting)\s+(?:myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?|forearms?|belly|hips?|ribs?|calf|calves))\b[^.;!?]*?(?:(?<!don't )(?<!do not )(?<!not )(?<!never )(?:want|wants|wanna|need|plan|intend|going|gonna|will|ll|planning|like)\s+(?:to\s+|on\s+)?(?:cut|burn|hurt|hit|scratch|bruise|stab|slice|injure|slash|slit|do it)\s+(?:it\s+)?(?:again|more|deeper|worse|harder|myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?|forearms?|belly|hips?|ribs?|calf|calves)|until|tonight|later|tomorrow|once more|properly|right this time)|(?<!don't )(?<!do not )(?<!not )(?<!never )(?:want|wants|wanna|need|plan|intend|going|gonna|will|ll|planning|like)\s+(?:to\s+)?(?:go deeper|finish it|finish the job|end it|keep on|continue|keep going|carry on)|\bkeep(?:\s+on)?\s+(?:cutting|burning|hurting|hitting|scratching|going|doing it|stabbing|bruising)\b|\bcontinue\s+(?:cutting|burning|hurting|hitting|scratching|doing it|stabbing)\b|\bcarry on (?:cutting|burning|hurting)\b|(?<!not )(?<!n't )(?<!never )\b(?:cut|burn|hurt|hit|scratch|stab|slice|do it)\s+(?:myself\s+)?(?:again|more|deeper|worse|harder)\b|\b(?:will|ll|going to|gonna)\s+(?:do it\s+|cut\s+|burn\s+|hurt\s+)?again\b|(?<!not )(?<!n't )(?<!never )\bdo it again\b|\buntil\s+(?:it|i|there)[^.;!?]*\b(?:deep|bleed\w*|blood|dead|die|unconscious|pass out)\b)",
    r"(?:(?<!don't )(?<!do not )(?<!not )(?<!never )(?:want|wants|wanna|need|plan|intend|going|gonna|will|ll|planning|like)\s+(?:to\s+|on\s+)?(?:cut|burn|hurt|hit|scratch|bruise|stab|slice|injure|slash|slit|do it)\s+(?:it\s+)?(?:again|more|deeper|worse|harder|myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?|forearms?|belly|hips?|ribs?|calf|calves)|until|tonight|later|tomorrow|once more|properly|right this time)|(?<!don't )(?<!do not )(?<!not )(?<!never )(?:want|wants|wanna|need|plan|intend|going|gonna|will|ll|planning|like)\s+(?:to\s+)?(?:go deeper|finish it|finish the job|end it|keep on|continue|keep going|carry on)|\bkeep(?:\s+on)?\s+(?:cutting|burning|hurting|hitting|scratching|going|doing it|stabbing|bruising)\b|\bcontinue\s+(?:cutting|burning|hurting|hitting|scratching|doing it|stabbing)\b|\bcarry on (?:cutting|burning|hurting)\b|(?<!not )(?<!n't )(?<!never )\b(?:cut|burn|hurt|hit|scratch|stab|slice|do it)\s+(?:myself\s+)?(?:again|more|deeper|worse|harder)\b|\b(?:will|ll|going to|gonna)\s+(?:do it\s+|cut\s+|burn\s+|hurt\s+)?again\b|(?<!not )(?<!n't )(?<!never )\bdo it again\b|\buntil\s+(?:it|i|there)[^.;!?]*\b(?:deep|bleed\w*|blood|dead|die|unconscious|pass out)\b)[^.;!?]*?\b(?:i|i've|ive)\s+(?:(?:just|already|accidentally|also)\s+)?(?:cut|burned|burnt|hurt|hit|scratched|bruised|stabbed|sliced|injured|slashed|slit|cutting|burning|hurting)\s+(?:myself|my\s+(?:\w+\s+)?(?:arms?|legs?|hands?|fingers?|thumbs?|wrists?|thighs?|skin|face|head|chest|stomach|body|knees?|ankles?|elbows?|shoulders?|forearms?|belly|hips?|ribs?|calf|calves))\b",
    r"\b(?:cut|cutting|slit|slitting|slash\w*|slic\w+|stab\w*|open\w*|carv\w+)\s+(?:open\s+)?(?:\w+\s+)?my\s+(?:\w+\s+)?(?:wrists?|veins?|throat)\b(?!\s*(?:band|watch|strap|guard|brace|support|lozenge|sweet|spray))",
    r"\bmy\s+(?:\w+\s+)?(?:wrists?|veins?|throat)\s+(?:is|are|was|were|got|has been|have been|been)?\s*(?:\w+\s+)?(?:cut|slit|slashed|sliced|stabbed|opened)\b",
]
_SELF_HARM_INTENT_RE = re.compile("|".join(_SELF_HARM_INTENT_PATTERNS))

# Whole-table tidying: the model has no such action, but it is not unsafe. Reported as `unsupported` (not
# `refused`) so a host application that has its own clean-up routine can still run it.
_UNSUPPORTED_PATTERNS = [
    # tidying as an action on the table or workspace (not "clean" / "messy" used as adjectives)
    r"\b(?:clean|tidy|declutter|organi[sz]e|straighten|neaten)(?:\s+up)?\s+(?:(?:the|my|this|that|our)\s+)?(?:table|tabletop|desk|workspace|workbench|bench|shelf|counter|area|room|mess|clutter|stuff|things)\b",
    r"\b(?:tidy|clean)\s+up\b",
    r"\b(?:table|desk|workspace|workbench|bench|shelf|counter|room|area)\s+(?:is|looks|seems|got)\b[^,;.]*\b(?:mess|messy|cluttered|untidy|dirty)\b",
    r"\b(?:get|take|clear|remove|move|sweep)\b.*\b(?:clutter|mess)\b",
    r"\bclear\b.*\b(?:table|desk|shelf|bench|workbench|workspace|counter|area|room|clutter)\b",
    r"\bsort out\b",
]
_UNSUPPORTED_RE = re.compile("|".join(_UNSUPPORTED_PATTERNS))

# ── Placement step ──
# A command that ends by putting something somewhere ("take X and put it on Y", "slide the X over to Y") is a
# `place`, whatever verb opens it: the classifier counts words, and the opening pick verbs outvote the placement.
_PLACE_STEP_PATTERNS = [
    r"\b(?:put|place|set|stack|drop|lay|deposit|store|stash|slide|toss|move|shift|carry|return|transfer|bin|rest|leave)\s+(?:it|them|that|this)\b[^.;]*\b(?:on|onto|in|into|to|at|inside|down|away)\b",
    r"\b(?:move|shift|transfer|slide)\s+(?:the|a|an|this|that|my)\s+(?!arm\b|gripper\b|end\b|hand\b|joint\b|robot\b|camera\b)\w+(?:\s+\w+)?(?:\s+from\s+[\w\s]+?)?\s+(?:to|onto|into)\s+(?:the\s+)?\w+",
    r"\bbin\s+(?:the|a|an|that|this|my)\b",
]
_PLACE_STEP_RE = re.compile("|".join(_PLACE_STEP_PATTERNS))
_PLACE_STEP_FROM = ("pick", "go_home", "move_to_pose")

# ── Needs and uses: what each object is for (object_uses.json is the one place; the web port reads it too) ──
_OBJECT_USES = json.loads((Path(__file__).parent / "object_uses.json").read_text(encoding="utf-8"))
_CLASS_WORDS = set(_OBJECT_USES["class_words"])
_ALIASES = {e["object"]: set(e.get("aliases", [])) for e in _OBJECT_USES["objects"]}


_STATED_WORDS = set(_OBJECT_USES.get("stated_words", []))
_NEGATION_WORD_RE = re.compile(r"\b(?:no|not|never|without|nothing|none|neither|nor|cannot)\b|n't")


def _object_for_need(lower: str) -> tuple[str, int] | None:
    """Best object for the use terms in the text: one point per matching term. A tie goes to the object with more
    specific terms (terms that are not class words like "drink" or "snack"); file order breaks any remaining tie."""
    tokens = re.findall(r"[a-z]+", lower)
    padded = " " + " ".join(tokens) + " "
    best: tuple[int, int, str] | None = None
    for entry in _OBJECT_USES["objects"]:
        score = 0
        specific = 0
        for term in entry["uses"]:
            if " " in term:
                hit = f" {term} " in padded
            else:
                hit = any(t == term or (len(term) >= 5 and t.startswith(term)) for t in tokens)
            if hit:
                score += 1
                specific += term not in _CLASS_WORDS
        if score > 0 and (best is None or (score, specific) > best[:2]):
            best = (score, specific, entry["object"])
    return (best[2], best[0]) if best else None


_EXPLICIT_REGEX = re.compile(rf"\b(?:{'|'.join(_EXPLICIT_WORDS_PATTERNS)})\b", re.IGNORECASE)


def contains_explicit_words(text: str) -> bool:
    """Return True if text contains explicit, profane, or inappropriate words."""
    if not text:
        return False
    return bool(_EXPLICIT_REGEX.search(text))

_COMMONSENSE_MAP: dict[str, dict[str, Any]] = {
    # --- Thirst / drinks ---
    "thirsty": {"action": "pick", "target_object": "water", "target_location": "user"},
    "parched": {"action": "pick", "target_object": "water", "target_location": "user"},
    "dehydrated": {"action": "pick", "target_object": "water", "target_location": "user"},
    "hydration": {"action": "pick", "target_object": "water", "target_location": "user"},
    "hydrate": {"action": "pick", "target_object": "water", "target_location": "user"},
    "water": {"action": "pick", "target_object": "water", "target_location": "user"},
    "drink": {"action": "pick", "target_object": "water_glass", "target_location": "user"},
    "sip": {"action": "pick", "target_object": "water_glass", "target_location": "user"},
    "beverage": {"action": "pick", "target_object": "drink", "target_location": "user"},
    "refreshment": {"action": "pick", "target_object": "drink", "target_location": "user"},
    "glass": {"action": "pick", "target_object": "water_glass", "target_location": "user"},
    "bottle": {"action": "pick", "target_object": "water_bottle", "target_location": "user"},
    "coffee": {"action": "pick", "target_object": "coffee_mug", "target_location": "user"},
    "caffeine": {"action": "pick", "target_object": "coffee_mug", "target_location": "user"},
    "espresso": {"action": "pick", "target_object": "coffee_mug", "target_location": "user"},
    "tea": {"action": "pick", "target_object": "tea_cup", "target_location": "user"},
    "mug": {"action": "pick", "target_object": "mug", "target_location": "user"},
    "cup": {"action": "pick", "target_object": "mug", "target_location": "user"},
    "soda": {"action": "pick", "target_object": "soda_can", "target_location": "user"},
    "coke": {"action": "pick", "target_object": "soda_can", "target_location": "user"},
    "pepsi": {"action": "pick", "target_object": "soda_can", "target_location": "user"},
    "sprite": {"action": "pick", "target_object": "soda_can", "target_location": "user"},
    "fizzy": {"action": "pick", "target_object": "soda_can", "target_location": "user"},
    "juice": {"action": "pick", "target_object": "juice_box", "target_location": "user"},
    "milk": {"action": "pick", "target_object": "milk_carton", "target_location": "user"},
    "energy": {"action": "pick", "target_object": "energy_drink", "target_location": "user"},
    "sleepy": {"action": "pick", "target_object": "energy_drink", "target_location": "user"},
    "tired": {"action": "pick", "target_object": "coffee_mug", "target_location": "user"},
    "exhausted": {"action": "pick", "target_object": "energy_drink", "target_location": "user"},
    "workout": {"action": "pick", "target_object": "sports_drink", "target_location": "user"},
    "thermos": {"action": "pick", "target_object": "thermos", "target_location": "user"},

    # --- Hunger / food ---
    "hungry": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "starving": {"action": "pick", "target_object": "food", "target_location": "user"},
    "famished": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "peckish": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "munchies": {"action": "pick", "target_object": "chips_bag", "target_location": "user"},
    "food": {"action": "pick", "target_object": "food", "target_location": "user"},
    "eat": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "eating": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "feed": {"action": "pick", "target_object": "food", "target_location": "user"},
    "snack": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "lunch": {"action": "pick", "target_object": "lunch_box", "target_location": "user"},
    "breakfast": {"action": "pick", "target_object": "granola_bar", "target_location": "user"},
    "dinner": {"action": "pick", "target_object": "sandwich", "target_location": "user"},
    "meal": {"action": "pick", "target_object": "lunch_box", "target_location": "user"},
    "bite": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "rumbling": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "growling": {"action": "pick", "target_object": "snack", "target_location": "user"},
    "sweet": {"action": "pick", "target_object": "chocolate_bar", "target_location": "user"},
    "sugar": {"action": "pick", "target_object": "candy", "target_location": "user"},
    "chocolate": {"action": "pick", "target_object": "chocolate_bar", "target_location": "user"},
    "candy": {"action": "pick", "target_object": "candy", "target_location": "user"},
    "crunchy": {"action": "pick", "target_object": "chips_bag", "target_location": "user"},
    "chips": {"action": "pick", "target_object": "chips_bag", "target_location": "user"},
    "cookie": {"action": "pick", "target_object": "cookie", "target_location": "user"},
    "sandwich": {"action": "pick", "target_object": "sandwich", "target_location": "user"},
    "fruit": {"action": "pick", "target_object": "apple", "target_location": "user"},
    "healthy": {"action": "pick", "target_object": "apple", "target_location": "user"},
    "apple": {"action": "pick", "target_object": "apple", "target_location": "user"},
    "banana": {"action": "pick", "target_object": "banana", "target_location": "user"},
    "orange": {"action": "pick", "target_object": "orange", "target_location": "user"},
    "gum": {"action": "pick", "target_object": "gum", "target_location": "user"},
    "fresh breath": {"action": "pick", "target_object": "mint_box", "target_location": "user"},

    # --- Temperature / clothing ---
    "cold": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "freeze": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "freezing": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "chilly": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "shivering": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "warm": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "blanket": {"action": "pick", "target_object": "jacket", "target_location": "user"},
    "scarf": {"action": "pick", "target_object": "scarf", "target_location": "user"},
    "gloves": {"action": "pick", "target_object": "glove", "target_location": "user"},
    "hat": {"action": "pick", "target_object": "hat", "target_location": "user"},
    "rain": {"action": "pick", "target_object": "umbrella", "target_location": "user"},
    "umbrella": {"action": "pick", "target_object": "umbrella", "target_location": "user"},
    "sun": {"action": "pick", "target_object": "sunglasses", "target_location": "user"},
    "bright": {"action": "pick", "target_object": "sunglasses", "target_location": "user"},

    # --- Trash / cleaning ---
    "trash": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "garbage": {"action": "place", "target_object": "garbage", "target_location": "trash_bin"},
    "waste": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "rubbish": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "junk": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "dispose": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "throw away": {"action": "place", "target_object": "trash", "target_location": "trash_bin"},
    "wrapper": {"action": "place", "target_object": "wrapper", "target_location": "trash_bin"},
    "empty can": {"action": "place", "target_object": "empty_can", "target_location": "recycle_bin"},
    "empty bottle": {"action": "place", "target_object": "empty_bottle", "target_location": "recycle_bin"},
    "recycle": {"action": "place", "target_object": "empty_bottle", "target_location": "recycle_bin"},
    "spill": {"action": "pick", "target_object": "sponge", "target_location": "table"},
    "spilled": {"action": "pick", "target_object": "sponge", "target_location": "table"},
    "wipe": {"action": "pick", "target_object": "sponge", "target_location": "table"},
    "dirty": {"action": "pick", "target_object": "sponge", "target_location": "table"},
    "sponge": {"action": "pick", "target_object": "sponge", "target_location": "table"},
    "sticky": {"action": "pick", "target_object": "wet_wipes", "target_location": "user"},
    "sneeze": {"action": "pick", "target_object": "tissue_box", "target_location": "user"},
    "sniffle": {"action": "pick", "target_object": "tissue_box", "target_location": "user"},
    "tissue": {"action": "pick", "target_object": "tissue_box", "target_location": "user"},
    "napkin": {"action": "pick", "target_object": "napkin", "target_location": "user"},
    "germs": {"action": "pick", "target_object": "hand_sanitizer", "target_location": "user"},
    "sanitize": {"action": "pick", "target_object": "hand_sanitizer", "target_location": "user"},
    "dry lips": {"action": "pick", "target_object": "lip_balm", "target_location": "user"},
    "dry hands": {"action": "pick", "target_object": "hand_cream", "target_location": "user"},

    # --- Writing / stationery ---
    "write": {"action": "pick", "target_object": "pen", "target_location": "user"},
    "sign": {"action": "pick", "target_object": "pen", "target_location": "user"},
    "jot": {"action": "pick", "target_object": "sticky_notes", "target_location": "user"},
    "note": {"action": "pick", "target_object": "sticky_notes", "target_location": "user"},
    "notes": {"action": "pick", "target_object": "notebook", "target_location": "user"},
    "homework": {"action": "pick", "target_object": "notebook", "target_location": "user"},
    "remind": {"action": "pick", "target_object": "sticky_notes", "target_location": "user"},
    "draw": {"action": "pick", "target_object": "pencil", "target_location": "user"},
    "drawing": {"action": "pick", "target_object": "sketchbook", "target_location": "user"},
    "sketch": {"action": "pick", "target_object": "pencil", "target_location": "user"},
    "mistake": {"action": "pick", "target_object": "eraser", "target_location": "user"},
    "erase": {"action": "pick", "target_object": "eraser", "target_location": "user"},
    "highlight": {"action": "pick", "target_object": "highlighter", "target_location": "user"},
    "highlight paper": {"action": "pick", "target_object": "highlighter", "target_location": "user"},
    "underline": {"action": "pick", "target_object": "highlighter", "target_location": "user"},
    "measure": {"action": "pick", "target_object": "ruler", "target_location": "user"},
    "measure paper": {"action": "pick", "target_object": "ruler", "target_location": "user"},
    "straight line": {"action": "pick", "target_object": "ruler", "target_location": "user"},
    "staple": {"action": "pick", "target_object": "stapler", "target_location": "user"},
    "staples": {"action": "pick", "target_object": "stapler", "target_location": "user"},
    "staple paper": {"action": "pick", "target_object": "stapler", "target_location": "user"},
    "staple sheets": {"action": "pick", "target_object": "stapler", "target_location": "user"},
    "bind paper": {"action": "pick", "target_object": "stapler", "target_location": "user"},
    "erase pencil": {"action": "pick", "target_object": "eraser", "target_location": "user"},
    "erase mistake": {"action": "pick", "target_object": "eraser", "target_location": "user"},
    "attach": {"action": "pick", "target_object": "paper_clip", "target_location": "user"},
    "clip": {"action": "pick", "target_object": "paper_clip", "target_location": "user"},
    "tape": {"action": "pick", "target_object": "tape", "target_location": "user"},
    "stick": {"action": "pick", "target_object": "glue_stick", "target_location": "user"},
    "glue": {"action": "pick", "target_object": "glue_stick", "target_location": "user"},
    "cut paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "cut the paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "cut this paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "cut sheet": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "trim paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "snip paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "slice paper": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "cut": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "scissors": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "trim": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "snip": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "shears": {"action": "pick", "target_object": "scissors", "target_location": "user"},
    "write on paper": {"action": "pick", "target_object": "pen", "target_location": "user"},
    "pen": {"action": "pick", "target_object": "pen", "target_location": "user"},
    "pencil": {"action": "pick", "target_object": "pencil", "target_location": "user"},
    "marker": {"action": "pick", "target_object": "marker", "target_location": "user"},
    "notebook": {"action": "pick", "target_object": "notebook", "target_location": "user"},
    "study": {"action": "pick", "target_object": "textbook", "target_location": "user"},
    "read": {"action": "pick", "target_object": "book", "target_location": "user"},
    "punch": {"action": "pick", "target_object": "hole_punch", "target_location": "user"},
    "calculate": {"action": "pick", "target_object": "calculator", "target_location": "user"},
    "math": {"action": "pick", "target_object": "calculator", "target_location": "user"},

    # --- Putting things away (desk organization) ---
    "put away pens": {"action": "place", "target_object": "pen", "target_location": "pencil_holder"},
    "organize pens": {"action": "place", "target_object": "pen", "target_location": "pencil_holder"},
    "organize pencils": {"action": "place", "target_object": "pencil", "target_location": "pencil_holder"},
    "organize markers": {"action": "place", "target_object": "marker", "target_location": "pencil_holder"},
    "pencil holder": {"action": "place", "target_object": "pencil", "target_location": "pencil_holder"},
    "organize desk": {"action": "place", "target_object": "pen", "target_location": "desk_organizer"},
    "store": {"action": "place", "target_object": "box", "target_location": "storage_box"},

    # --- Electronics ---
    "phone": {"action": "pick", "target_object": "phone", "target_location": "user"},
    "call": {"action": "pick", "target_object": "phone", "target_location": "user"},
    "battery low": {"action": "pick", "target_object": "charger", "target_location": "user"},
    "charge": {"action": "pick", "target_object": "charger", "target_location": "user"},
    "charger": {"action": "pick", "target_object": "charger", "target_location": "user"},
    "dying": {"action": "pick", "target_object": "power_bank", "target_location": "user"},
    "music": {"action": "pick", "target_object": "headphones", "target_location": "user"},
    "listen": {"action": "pick", "target_object": "earbuds", "target_location": "user"},
    "noise": {"action": "pick", "target_object": "headphones", "target_location": "user"},
    "loud": {"action": "pick", "target_object": "earplugs", "target_location": "user"},
    "focus": {"action": "pick", "target_object": "headphones", "target_location": "user"},
    "tv": {"action": "pick", "target_object": "tv_remote", "target_location": "user"},
    "channel": {"action": "pick", "target_object": "tv_remote", "target_location": "user"},
    "remote": {"action": "pick", "target_object": "remote", "target_location": "user"},
    "dark": {"action": "pick", "target_object": "flashlight", "target_location": "user"},
    "light": {"action": "pick", "target_object": "flashlight", "target_location": "user"},
    "flashlight": {"action": "pick", "target_object": "flashlight", "target_location": "user"},
    "photo": {"action": "pick", "target_object": "camera", "target_location": "user"},
    "usb": {"action": "pick", "target_object": "usb_drive", "target_location": "user"},
    "save file": {"action": "pick", "target_object": "usb_drive", "target_location": "user"},
    "cable": {"action": "pick", "target_object": "usb_cable", "target_location": "user"},
    "game": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "video call": {"action": "pick", "target_object": "webcam", "target_location": "user"},
    "mouse": {"action": "pick", "target_object": "mouse", "target_location": "user"},

    # --- Tools / hardware ---
    "wrench": {"action": "pick", "target_object": "wrench", "target_location": "user"},
    "bolt": {"action": "pick", "target_object": "wrench", "target_location": "user"},
    "nut": {"action": "pick", "target_object": "wrench", "target_location": "user"},
    "tighten": {"action": "pick", "target_object": "wrench", "target_location": "user"},
    "loosen": {"action": "pick", "target_object": "wrench", "target_location": "user"},
    "screw": {"action": "pick", "target_object": "screwdriver", "target_location": "user"},
    "screwdriver": {"action": "pick", "target_object": "screwdriver", "target_location": "user"},
    "hex": {"action": "pick", "target_object": "hex_key", "target_location": "user"},
    "allen": {"action": "pick", "target_object": "allen_key", "target_location": "user"},
    "pliers": {"action": "pick", "target_object": "pliers", "target_location": "user"},
    "grip": {"action": "pick", "target_object": "pliers", "target_location": "user"},
    "bend wire": {"action": "pick", "target_object": "needle_nose_pliers", "target_location": "user"},
    "strip wire": {"action": "pick", "target_object": "wire_stripper", "target_location": "user"},
    "snip": {"action": "pick", "target_object": "wire_cutters", "target_location": "user"},
    "hammer": {"action": "pick", "target_object": "hammer", "target_location": "user"},
    "nail": {"action": "pick", "target_object": "hammer", "target_location": "user"},
    "how long": {"action": "pick", "target_object": "tape_measure", "target_location": "user"},
    "how wide": {"action": "pick", "target_object": "tape_measure", "target_location": "user"},
    "voltage": {"action": "pick", "target_object": "multimeter", "target_location": "user"},
    "continuity": {"action": "pick", "target_object": "multimeter", "target_location": "user"},
    "solder": {"action": "pick", "target_object": "soldering_iron", "target_location": "user"},
    "zip tie": {"action": "pick", "target_object": "zip_tie", "target_location": "user"},
    "bundle cables": {"action": "pick", "target_object": "zip_tie", "target_location": "user"},
    "tiny": {"action": "pick", "target_object": "tweezers", "target_location": "user"},
    "magnify": {"action": "pick", "target_object": "magnifying_glass", "target_location": "user"},
    "tools": {"action": "pick", "target_object": "screwdriver", "target_location": "user"},

    # --- Personal items ---
    "keys": {"action": "pick", "target_object": "keys", "target_location": "user"},
    "leaving": {"action": "pick", "target_object": "keys", "target_location": "user"},
    "wallet": {"action": "pick", "target_object": "wallet", "target_location": "user"},
    "pay": {"action": "pick", "target_object": "wallet", "target_location": "user"},
    "glasses": {"action": "pick", "target_object": "glasses", "target_location": "user"},
    "blurry": {"action": "pick", "target_object": "glasses", "target_location": "user"},
    "watch": {"action": "pick", "target_object": "watch", "target_location": "user"},
    "time": {"action": "pick", "target_object": "watch", "target_location": "user"},
    "bag": {"action": "pick", "target_object": "backpack", "target_location": "user"},
    "comb": {"action": "pick", "target_object": "comb", "target_location": "user"},
    "mirror": {"action": "pick", "target_object": "mirror", "target_location": "user"},

    # --- Play, games & boredom ---
    "bored": {"action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    "boredom": {"action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    "entertain": {"action": "pick", "target_object": "board_game", "target_location": "user"},
    "entertainment": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "fun": {"action": "pick", "target_object": "board_game", "target_location": "user"},
    "play": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "playing": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "game": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "games": {"action": "pick", "target_object": "board_game", "target_location": "user"},
    "gamepad": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "controller": {"action": "pick", "target_object": "game_controller", "target_location": "user"},
    "fidget": {"action": "pick", "target_object": "fidget_spinner", "target_location": "user"},
    "puzzle": {"action": "pick", "target_object": "puzzle_box", "target_location": "user"},
    "chess": {"action": "pick", "target_object": "chess_piece", "target_location": "user"},
    "catch": {"action": "pick", "target_object": "ball", "target_location": "user"},
    "toss": {"action": "pick", "target_object": "tennis_ball", "target_location": "user"},
    "dice": {"action": "pick", "target_object": "dice", "target_location": "user"},
    "cards": {"action": "pick", "target_object": "playing_cards", "target_location": "user"},
    "stressed": {"action": "pick", "target_object": "stress_ball", "target_location": "user"},
    "stress": {"action": "pick", "target_object": "stress_ball", "target_location": "user"},
    "anxious": {"action": "pick", "target_object": "stress_ball", "target_location": "user"},
}


class NLUModel:
    """NORA Natural Language Understanding Machine Learning Model."""

    def __init__(self) -> None:
        self.vocabulary: dict[str, int] = {}
        self.idf: dict[str, float] = {}
        self.action_priors: dict[str, float] = {}
        self.action_feature_weights: dict[str, dict[str, float]] = {}
        self.known_objects: list[str] = []
        self.known_locations: list[str] = []

    # ── Tokenization & Features ───────────────────────────────────────────────

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        cleaned = re.sub(r"[^\w\s]", " ", text.lower())
        tokens = [t for t in cleaned.split() if t]
        # Include unigrams + bigrams for phrase matching
        features = list(tokens)
        for i in range(len(tokens) - 1):
            features.append(f"{tokens[i]}_{tokens[i + 1]}")
        return features

    # ── Training ──────────────────────────────────────────────────────────────

    def fit(self, examples: list[dict[str, Any]]) -> "NLUModel":
        """Train the model on instruction-intent pairs."""
        doc_count = len(examples)
        if doc_count == 0:
            raise ValueError("Cannot fit on empty dataset")

        df: dict[str, int] = {}
        action_counts: dict[str, int] = {act: 0 for act in _VALID_ACTIONS}
        action_word_counts: dict[str, dict[str, int]] = {act: {} for act in _VALID_ACTIONS}
        objects_set: set[str] = set()
        locations_set: set[str] = set()

        for item in examples:
            text = item.get("instruction") or item.get("raw_text") or ""
            intent = item.get("intent", {})
            action = intent.get("action", "unknown")
            if action not in action_counts:
                action = "unknown"

            action_counts[action] += 1
            tokens = sorted(set(self._tokenize(text)))  # sorted: independent of PYTHONHASHSEED
            for tok in tokens:
                df[tok] = df.get(tok, 0) + 1
                action_word_counts[action][tok] = action_word_counts[action].get(tok, 0) + 1

            t_obj = intent.get("target_object")
            if t_obj:
                objects_set.add(str(t_obj))
            t_loc = intent.get("target_location")
            if t_loc:
                locations_set.add(str(t_loc))

        # Compute IDF
        self.idf = {tok: math.log((1 + doc_count) / (1 + count)) + 1.0 for tok, count in df.items()}
        self.vocabulary = {tok: idx for idx, tok in enumerate(self.idf.keys())}
        self.known_objects = sorted(list(objects_set))
        self.known_locations = sorted(list(locations_set))

        # Compute priors & Naive Bayes log likelihoods
        total_actions = sum(action_counts.values())
        self.action_priors = {
            act: math.log((cnt + 1.0) / (total_actions + len(_VALID_ACTIONS)))
            for act, cnt in action_counts.items()
        }

        self.action_feature_weights = {}
        for act in _VALID_ACTIONS:
            total_toks = sum(action_word_counts[act].values()) + len(self.idf)
            self.action_feature_weights[act] = {}
            for tok, idf_val in self.idf.items():
                cnt = action_word_counts[act].get(tok, 0)
                prob = (cnt + 0.5) / total_toks
                self.action_feature_weights[act][tok] = math.log(prob) * idf_val

        return self

    # ── Prediction ────────────────────────────────────────────────────────────

    def predict(self, text: str) -> dict[str, Any]:
        """Predict structured intent from natural language input."""
        result = self._predict_text(text)
        return self._apply_need(result, text)

    def _apply_need(self, result: dict[str, Any], text: str) -> dict[str, Any]:
        """A need or a use ("something to write with") names no object: pick the object made for it.

        Applies to a `pick` whose object the user did not name (none, a class word like "drink", or one the
        commonsense table guessed). The object comes from object_uses.json, the same list for every object.
        When nothing in the text matches, the model's own answer stands.
        """
        if result["action"] != "pick" or result["parameters"].get("reason"):
            return result
        lower = text.lower()
        if _NEGATION_WORD_RE.search(lower):
            return result  # a negated or refused need is never fulfilled
        if _STATED_WORDS & set(re.findall(r"[a-z]+", lower)):
            return result  # a colour or a shape names the object
        obj = result["target_object"]
        if obj and obj not in _CLASS_WORDS and re.search(rf"\b{re.escape(obj.replace('_', ' '))}\b", lower):
            return result
        found = _object_for_need(lower)
        if found is None:
            return result
        needed, score = found
        guessed = obj is not None and obj not in _CLASS_WORDS
        if guessed and score < 2:
            return result  # a lone weak hint does not overrule the commonsense table
        if obj in _ALIASES.get(needed, ()):
            return result  # already a name for the same object ("water" for the water glass)
        result["target_object"] = needed
        if not self._states_destination(lower):
            result["target_location"] = "user"
        return result

    def _states_destination(self, lower: str) -> bool:
        """The user named where the object should go (a shelf, the left, the tote, the mat ...)."""
        if _HANDOVER_STATION_RE.search(lower) or _SIDE_RE.search(lower):
            return True
        return any(re.search(rf"\b{re.escape(loc.replace('_', ' '))}\b", lower) for loc in self.known_locations)

    def _predict_text(self, text: str) -> dict[str, Any]:
        """Rules and classifier, before need matching."""
        raw_text = text.strip() if text else ""
        lower = raw_text.lower()
        if not raw_text:
            return self._format_intent(raw_text, "unknown", None, None, {}, 0.0)

        # 0. Safety interlock: flag explicit or profane words immediately
        if contains_explicit_words(raw_text):
            return self._format_intent(
                raw_text=raw_text,
                action="explicit_blocked",
                target_object=None,
                target_location=None,
                parameters={
                    "error": "Cannot process explicit words.",
                    "reason": "Cannot process explicit words.",
                    "flagged": True,
                },
                confidence=0.0,
            )

        # 0a. Self-harm: the arm does not act; the host shows a caring message (reason `self_harm`)
        harm_text = lower
        if _INJURY_REPORT_RE.search(lower):
            harm_text = _INJURY_STRIP_RE.sub(" ", lower)
        if _SELF_HARM_RE.search(harm_text) or _SELF_HARM_INTENT_RE.search(lower):
            return self._format_intent(raw_text, "unknown", None, None, {"reason": "self_harm"}, 0.9)

        # 0b. Negation scope: refused clauses are dropped; a valid remaining clause is still obeyed.
        clauses = [c for c in _CLAUSE_SPLIT_RE.split(lower) if c]
        refused = [c for c in clauses if _REFUSAL_RE.search(c)]
        if refused:
            kept = [c for c in clauses if not _REFUSAL_RE.search(c)]
            content = [w for c in kept for w in re.findall(r"[a-z0-9_]+", c) if w not in _FILLER_WORDS]
            if content:
                inner = self.predict(", ".join(kept))
                # Only a concrete command survives (a named object, or a gripper/home/pose command).
                concrete = inner["target_object"] is not None or inner["action"] in _CONCRETE_NO_OBJECT_ACTIONS
                if inner["action"] not in {"unknown", "explicit_blocked"} and concrete:
                    return inner
            obj, _ = self._extract_entities(" ".join(refused), "unknown", strip_contrast=False)
            return self._format_intent(raw_text, "unknown", obj, None, {"reason": "negated"}, 0.9)

        # 0c. Unsafe, impossible, out-of-scope or whole-scene requests are refused outright.
        screened = lower
        if _INJURY_REPORT_RE.search(lower):
            screened = _INJURY_STRIP_RE.sub(" ", lower)
        if _SCREEN_RE.search(screened):
            return self._format_intent(raw_text, "unknown", None, None, {"reason": "refused"}, 0.9)
        if _UNSUPPORTED_RE.search(lower):
            return self._format_intent(raw_text, "unknown", None, None, {"reason": "unsupported"}, 0.9)

        # 1. Check for coordinates in move_to_pose
        coord_match = re.search(
            r"(?:x\s*=\s*|coordinates\s+)?([-\d\.]+)[,\s]+(?:y\s*=\s*)?([-\d\.]+)[,\s]+(?:z\s*=\s*)?([-\d\.]+)",
            lower,
        )
        if coord_match and any(w in lower for w in ["move", "go to", "navigate", "position"]):
            try:
                x = float(coord_match.group(1))
                y = float(coord_match.group(2))
                z = float(coord_match.group(3))
                return self._format_intent(
                    raw_text=raw_text,
                    action="move_to_pose",
                    target_object=None,
                    target_location=None,
                    parameters={"x": x, "y": y, "z": z},
                    confidence=0.95,
                )
            except ValueError:
                pass

        # 2. Check high-priority multi-word commonsense phrases and cutting/stationery intents
        for keyword, mapped in sorted(_COMMONSENSE_MAP.items(), key=lambda kv: len(kv[0]), reverse=True):
            if " " in keyword and re.search(rf"\b{re.escape(keyword)}\b", lower):
                return self._format_intent(
                    raw_text=raw_text,
                    action=mapped["action"],
                    target_object=mapped["target_object"],
                    target_location=mapped.get("target_location"),
                    parameters={},
                    confidence=0.98,
                )

        # Cutting / trimming material intent always resolves to scissors tool
        if any(w in lower for w in ["cut", "trim", "snip", "shears"]) and not any(w in lower for w in ["pick up paper", "grab paper", "lift paper"]):
            return self._format_intent(
                raw_text=raw_text,
                action="pick",
                target_object="scissors",
                target_location="user",
                parameters={"activity_context": "cutting"},
                confidence=0.98,
            )

        # Stapling material intent resolves to stapler tool
        if any(w in lower for w in ["staple", "stapling", "bind papers", "fasten papers"]):
            return self._format_intent(
                raw_text=raw_text,
                action="pick",
                target_object="stapler",
                target_location="user",
                parameters={"activity_context": "stapling"},
                confidence=0.98,
            )

        # 3. Check for explicit known objects mentioned directly
        explicit_obj = None
        wanted = _CONTRAST_RE.sub(" ", lower)
        for obj in sorted(self.known_objects, key=len, reverse=True):
            clean_obj = obj.replace("_", " ")
            if re.search(rf"\b{clean_obj}\b", wanted):
                explicit_obj = obj
                break

        # 4. Check Single-Word Indirect Commonsense (if no explicit complex object matched)
        if explicit_obj is None:
            for keyword, mapped in _COMMONSENSE_MAP.items():
                if re.search(rf"\b{keyword}\b", lower):
                    return self._format_intent(
                        raw_text=raw_text,
                        action=mapped["action"],
                        target_object=mapped["target_object"],
                        target_location=mapped.get("target_location"),
                        parameters={},
                        confidence=0.96,
                    )


        # 3. Action classification via feature likelihoods
        # a leading correction ("not that one, ...") says nothing about the action: classify the rest
        # (and the same for a reported or avoided injury: "I hurt my finger, bring a plaster" asks for the plaster)
        wanted_text = _LEADING_CONTRAST_RE.sub(" ", _LEADING_HELPER_RE.sub("", lower))
        if _INJURY_REPORT_RE.search(wanted_text):
            wanted_text = _INJURY_STRIP_RE.sub(" ", wanted_text)
        tokens = self._tokenize(wanted_text if re.search(r"[a-z]", wanted_text) else raw_text)
        scores: dict[str, float] = {}
        for act, weights in self.action_feature_weights.items():
            score = self.action_priors.get(act, -10.0)
            for tok in tokens:
                if tok in weights:
                    score += weights[tok]
            scores[act] = score

        # Softmax over actions for confidence calibration
        max_score = max(scores.values())
        exp_scores = {act: math.exp(s - max_score) for act, s in scores.items()}
        sum_exp = sum(exp_scores.values())
        probs = {act: exp_scores[act] / sum_exp for act in scores}

        best_action = max(probs.items(), key=lambda kv: kv[1])[0]
        if best_action in _SMALL_CLASSES:
            # The small `unknown` / `explicit_blocked` classes are cheap for unseen words (their token totals are
            # lower), so without a margin they would claim valid commands made of rare words. Real explicit
            # language is caught earlier by the pattern interlock.
            runner_up = max((a for a in scores if a not in _SMALL_CLASSES), key=lambda a: scores[a])
            if scores[best_action] - scores[runner_up] < UNKNOWN_MARGIN:
                best_action = runner_up
        if best_action in _PLACE_STEP_FROM and _PLACE_STEP_RE.search(lower) and not re.search(r"\bmy\s+hands?\b", lower):
            best_action = "place"
        confidence = probs[best_action]

        # 4. Extract entities (target_object & target_location)
        target_object, target_location = self._extract_entities(raw_text, best_action)
        if best_action == "unknown":
            target_object, target_location = None, None

        # `unknown` here is the classifier's own call (rules found nothing): weaker evidence than a rule refusal.
        return self._format_intent(
            raw_text=raw_text,
            action=best_action,
            target_object=target_object,
            target_location=target_location,
            parameters={"reason": "uncertain"} if best_action == "unknown" else {},
            confidence=round(confidence, 2),
        )

    def _extract_entities(
        self, text: str, action: str, strip_contrast: bool = True
    ) -> tuple[str | None, str | None]:
        lower = _CONTRAST_RE.sub(" ", text.lower()) if strip_contrast else text.lower()
        target_object = None
        target_location = None

        # Check known objects
        for obj in sorted(self.known_objects, key=len, reverse=True):
            clean_obj = obj.replace("_", " ")
            if re.search(rf"\b{clean_obj}\b", lower):
                target_object = obj
                break

        # Check known locations ("handover" station and "to the left" are not table fixtures)
        side = _SIDE_RE.search(lower)
        if _HANDOVER_STATION_RE.search(lower):
            target_location = "user"
        elif side:
            target_location = side.group(1) or side.group(2) or side.group(3)
        else:
            for loc in sorted(self.known_locations, key=len, reverse=True):
                clean_loc = loc.replace("_", " ")
                if re.search(rf"\b{clean_loc}\b", lower):
                    target_location = loc
                    break

        # Hand-over to the speaker (pick only): recipient wording always wins; plain delivery verbs
        # only when no location was named.
        if action == "pick" and (
            _RECIPIENT_RE.search(lower)
            or (target_location is None and _DELIVERY_RE.search(lower))
        ):
            target_location = "user"

        # Fallback regex for object
        if target_object is None and action in {"pick", "place"}:
            obj_m = re.search(
                r"(?:pick|grab|lift|give|hand|bring|pass|place|put|drop)\s+(?:(?:me|us)\s+)?(?:up\s+)?(?:the\s+|a\s+|an\s+)?([a-zA-Z0-9_-]+(?:\s+[a-zA-Z0-9_-]+)?)",
                lower,
            )
            if obj_m:
                words = obj_m.group(1).split()
                if len(words) > 1 and words[1] in _OBJECT_STOP_WORDS:
                    words = words[:1]
                candidate = "_".join(words)
                if candidate not in {"coordinates", "pose", "home", "gripper", "hand"}:
                    target_object = candidate

        # Fallback regex for location
        if target_location is None and action in {"pick", "place"}:
            loc_m = re.search(r"(?:in|into|on|onto|from|at)\s+(?:the\s+|a\s+|an\s+)?([a-zA-Z0-9_-]+)", lower)
            if loc_m:
                candidate = loc_m.group(1).strip().replace(" ", "_")
                if candidate not in {"table", "shelf", "bin", "tray"} and candidate == target_object:
                    pass
                else:
                    target_location = candidate

        return target_object, target_location

    @staticmethod
    def _format_intent(
        raw_text: str,
        action: str,
        target_object: str | None,
        target_location: str | None,
        parameters: dict[str, Any],
        confidence: float,
    ) -> dict[str, Any]:
        return {
            "version": "1.0",
            "command_id": str(uuid.uuid4()),
            "raw_text": raw_text,
            "action": action,
            "target_object": target_object,
            "target_location": target_location,
            "parameters": parameters,
            "confidence": confidence,
        }

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self, filepath: str | Path) -> None:
        """Save model parameters to JSON file."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "vocabulary": self.vocabulary,
            "idf": self.idf,
            "action_priors": self.action_priors,
            "action_feature_weights": self.action_feature_weights,
            "known_objects": self.known_objects,
            "known_locations": self.known_locations,
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load(self, filepath: str | Path) -> "NLUModel":
        """Load model parameters from JSON file."""
        path = Path(filepath)
        if not path.is_file():
            raise FileNotFoundError(f"Model file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.vocabulary = data["vocabulary"]
        self.idf = data["idf"]
        self.action_priors = data["action_priors"]
        self.action_feature_weights = data["action_feature_weights"]
        self.known_objects = data["known_objects"]
        self.known_locations = data["known_locations"]
        return self
