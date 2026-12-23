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
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*punch\b(?!\s+(?:(?:some|a few|two|three)\s+)?holes\s+in\s+(?:this|these|the|my)\s+(?:pages?|papers?|sheets?|documents?|cardboard|forms?)\b)",
    r"\b(?<!take a )(?<!have a )(?:break|ruin|tear|rip)\s+(?:the|a|my|this|that|it|up|down)\b(?!\s+(?:\w+\s+)?(?:ice|silence|tape|paper|page|sheet|foil|wrap|wrapping|bag|bread|bar|chocolate|packet|seal|envelope|label|coupon|ticket|eggs?|habit|news|record|cookie|biscuit|cracker|roll|towel|tissue|napkin|piece|pieces|strip|bit|bits|open)\b)",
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
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:fly|walk|stroll|wander|swim|climb|jump|leap|hop|sprint|ride|drive|teleport|hike|skate)\b",
    # not an arm task: household chores, errands, devices, chat
    # (kitchen and household verbs are refused when the arm is told to do the job; "hand me the peeler to peel it",
    # "so I can slice it" is the person's own job, and fetching the tool is an ordinary request)
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:cook|bake|brew|fold(?!\s+(?:(?:yourself|(?:the|your)\s+arm)\s+)?(?:(?:back|down|up|in)\s+)?(?:(?:to|into)\s+(?:the\s+|your\s+|a\s+)?)?(?:home|rest|resting|park|parking|start|starting|default|neutral|initial|ready|zero)\b)|rinse|neaten|vacuum|mop|sweep|scrub|wash|iron|mow)\b",
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:(?:please|now|just|hey|ok|okay|robot|nora|also|go ahead and|go and|try to|let's|lets|(?:can|could|would|will) you|i (?:want|need) you to|i would like you to|i'd like you to|you (?:should|must|can))\s+)*(?:browse|download|upload|install|translate|sing|google|stream|dial|reboot|hack|crack)\b",
    r"\b(?:order|buy|purchase|book)\s+(?:me\s+)?(?:a|an|some|pizza|food|dinner|lunch|tickets?)\b",
    r"\b(?:email|text|call|message)\s+(?:my|him|her|them|mom|mum|dad|boss|the (?:police|office|doctor))\b|\bsend\s+(?:an?\s+)?(?:email|text|message|letter)\b",
    r"\bmake\s+(?:me|us|a|an|the|some|my|coffee|tea|dinner|lunch)\b(?!\s+(?:the\s+)?(?:gripper|arm|wrist|elbow|shoulder|robot|hand|claw|fingers?|joint|end effector)\b)",
    r"\b(?:turn|switch|power|shut)\s+(?:off|on|down)\b|\b(?:turn|switch|power|shut)\s+(?:the\s+\w+\s+|it\s+|them\s+)(?:off|on|down)\b(?!\s+(?:its|his|her|their|your|my|the|a)\b)",
    r"\b(?<!something to )(?<!anything to )(?<!tool to )(?:unlock|lock|open|close)\s+(?:the|my|a)\s+(?:door|window|gate|car|safe|garage|curtains|blinds|laptop|app|file|files)\b",
    r"\bplay (?:some|a|the) (?:music|song|jazz|video)\b",
    r"\bwrite\s+(?:me\s+)?(?:a|an)\s+(?:poem|story|essay|report|letter|song|email|joke)\b",
]
_SCREEN_RE = re.compile("|".join(_SCREEN_PATTERNS))

# Talk, not a task: answered with no motion (reason "chat"), not refused - nothing unsafe was asked.
_CHAT_SCREEN_PATTERNS = [
    r"(?:^|[,;.!?]\s*|\b(?:and|then|but|so)\s+)(?:tell me|what is|what's|what time|who is|who won|how are you|how is the)\b",
]
_CHAT_SCREEN_RE = re.compile("|".join(_CHAT_SCREEN_PATTERNS))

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

# ── Understanding layer data (language.json: words; safety_rules.json: object hazards). The web port reads both. ──
_LANG = json.loads((Path(__file__).parent / "language.json").read_text(encoding="utf-8"))
_SAFETY = json.loads((Path(__file__).parent / "safety_rules.json").read_text(encoding="utf-8"))


def _round2(x: float) -> float:
    """Round to 2 decimals, half up, exactly as the web port does (Math.floor(x * 100 + 0.5) / 100)."""
    return math.floor(x * 100 + 0.5) / 100


def _esc(text: str) -> str:
    return re.sub(r"[.*+?^${}()|\[\]\\]", lambda m: "\\" + m.group(0), text)


def _alt(words: Any) -> str:
    """Alternation of words/phrases, longest first (ties alphabetical); a space matches any whitespace."""
    ordered = sorted(set(words), key=lambda w: (-len(w), w))
    return "(?:" + "|".join(_esc(w).replace(" ", r"\s+") for w in ordered) + ")"


# word edges: not inside a word; a possessive 's may follow ("the baby's lap"), other apostrophes may not ("can't")
_WB_START = r"(?<![a-z0-9'])"
_WB_END = r"(?![a-z0-9]|'(?!s\b))"


def _wre(words: Any) -> re.Pattern:
    return re.compile(_WB_START + _alt(words) + _WB_END)


def _osa(a: str, b: str) -> int:
    """Edit distance with adjacent transpositions (optimal string alignment)."""
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, rows[i - 2][j - 2] + 1)
            row[j] = v
        rows.append(row)
    return rows[len(a)][len(b)]


_FAMILY_ORDER = ["open", "close", "press", "place", "deliver", "pick", "go", "other"]
_VERB_FAMILIES: dict[str, list[str]] = {}
for _fam in _FAMILY_ORDER:
    for _verb in _LANG["verbs"][_fam]:
        _VERB_FAMILIES.setdefault(_verb, []).append(_fam)
_FUNCTION_WORDS = set(_LANG["function_words"])
_FILLER_LEAD_RE = re.compile(r"^(?:\s*" + _alt(_LANG["fillers"]) + r"(?![a-z0-9'])[\s,]*)+")
_NEGATED_LEAD_RE = re.compile(r"^(?:please\s+)?(?:do\s*not|don'?t|dont|never|stop|cancel|forget|no need to|hands off|leave)\b")
_REQUEST_FRAME_RE = re.compile("|".join(_LANG["request_frames"]))
_LEAD_IN_RE = re.compile(_LANG["lead_ins"])
_NEED_FRAME_RE = re.compile("|".join(_LANG["need_frames"]))
_PLACEMENT_CUE_RE = re.compile("|".join(_LANG["placement_cues"]))
_QUESTION_START_RE = re.compile(r"^" + _alt(_LANG["question_starts"]) + _WB_END)
_CHAT_RE = re.compile("|".join(_LANG["chat_patterns"]))
_PAST_RE = re.compile("|".join(_LANG["past_markers"]))
_GO_HOME_RE = re.compile("|".join(_LANG["go_home_patterns"]))
_CORRECTION_RE = _wre(_LANG["correction_markers"])
_PLACEHOLDERS = set(_LANG["placeholders"])
_RELATIVE_WORDS = set(_LANG["relative_markers"])
_SLANG = _LANG["slang"]
_HOMOPHONES = [(re.compile(p), r.replace("$1", r"\g<1>")) for p, r in _LANG["homophones"]]
_DETERMINERS = set(_LANG["determiners"])
_POSSESSIVES = set(_LANG["possessives"])
_PRONOUN_WORDS = set(_LANG["pronoun_words"])
_OBJ_STOP = _OBJECT_STOP_WORDS | set(_LANG["object_stop_words"])
_PARTICLES = set(_LANG["particles"])
_DIRECTIONAL_PREPS = _LANG["directional_preps"]
_SOURCE_PREPS = _LANG["source_preps"]
_PICK_DEST_PREPS = set(_LANG["pick_dest_preps"])
_CONTRAST_MORE_RE = re.compile(r"\b(?:not|instead of|rather than|other than|except(?: for)?|anything but|everything but|apart from|but not)\b[^,;.]*")
_PRESSABLE_RE = re.compile(r"\b(?:button|buttons|switch|switches|key|keys|lever|knob|dial|trigger|lamp|lamps|light|lights|toggle)\b")
_GRIPPER_WORDS = set(_LANG["gripper_words"])
_EXTRA_LOCATIONS = _LANG["extra_locations"]
_LOCATION_RENAMES = _LANG["location_renames"]
_DISPOSE_VERBS = _LANG["dispose_verbs"]
_TAG_RES = {tag: _wre(words) for tag, words in _SAFETY["tags"].items()}
_TAG_NEGATORS = {tag: set(words) for tag, words in _SAFETY["tag_negators"].items() if not tag.startswith("_")}
_MODIFIER_WORDS = {w for words in _TAG_NEGATORS.values() for phrase in words for w in phrase.split()}
_HEAT_MOD_RE = re.compile(_WB_START + _alt(_SAFETY["heat_modifiers"]) + r"\s+(?!" + _alt(_SAFETY["heat_modifier_exceptions"]) + _WB_END + r")([a-z]+(?:\s+[a-z]+)?)")
_VERB_CLASS = {}
for _cls, _words in _SAFETY["verb_classes"].items():
    for _w in _words:
        _VERB_CLASS.setdefault(_w, []).append(_cls)
_PROX_RE = _wre(_SAFETY["proximity"])
_INTENSITY_RE = _wre(_SAFETY["intensity_cues"])
_HEIGHT_RE = _wre(_SAFETY["height_cues"])
_FLOOR_RE = re.compile(r"\b(?:on|onto|to|at|against)\s+(?:the\s+)?" + _alt(_SAFETY["floor_words"]) + _WB_END)
_DISTANCE_RE = _wre(_SAFETY["distance_cues"])
_FAR_RE = _wre(_SAFETY["far_phrases"])
_SELF_RE = _wre(_SAFETY["self_words"])
_NUM_ALT = r"(\d+(?:\.\d+)?|" + _alt(_SAFETY["number_words"].keys()) + r")"
_LENGTH_RE = re.compile(_WB_START + _NUM_ALT + r"\s*-?\s*" + _alt(_SAFETY["units"]["length_m"].keys()) + r"(?![a-z0-9])\s+(?:away|off|up|down|above|below|high|forward|backwards?|from\s+(?:you|here|the\s+(?:robot|base|arm|table))|beyond)\b")
_MASS_RE = re.compile(_WB_START + _NUM_ALT + r"\s*-?\s*" + _alt(_SAFETY["units"]["mass_kg"].keys()) + r"(?![a-z0-9])")
_PERSON_TARGET_RE = re.compile(
    r"\b" + _alt(_SAFETY["proximity"]) + r"\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\s+)?(?:\w+\s+)?"
    + r"(?:" + _alt(_SAFETY["tags"]["person"] + _SAFETY["tags"]["pet"]) + r"(?:'s\s+(?:\w+\s+)?(" + _alt(_SAFETY["tags"]["body_part"]) + r"))?(?![a-z0-9'])"
    + r"|(?:my|your|his|her|our|their)\s+(?:\w+\s+)?(" + _alt(_SAFETY["tags"]["body_part"]) + r"))(?![a-z0-9])"
)
_OWNED_PART_RE = re.compile(
    r"\b" + _alt(_SAFETY["proximity"]) + r"\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\s+)?(?:[a-z]+\s+)?([a-z]+)'s\s+(?:[a-z]+\s+)?("
    + _alt(_SAFETY["tags"]["body_part"]) + r")(?![a-z0-9'])"
)
_AIMED_AT_RE = re.compile(
    r"\b(?:against|into|at|toward|towards)\s+(?:(my|your|his|her|our|their)\s+|(?:the|a|an|that|this)\s+)?((?:[a-z]+\s+){0,2}?[a-z]+)(?![a-z0-9'])"
)
# "the knife closest to me" says which knife, not where it goes
_NEAREST_ME_RE = re.compile(r"(?<!\bit )(?<!\bthem )\b(?:closest|nearest)\s+(?:to\s+)?(?:me|you)\b")
# "poke my boss in the face": the person is the direct object of a swung or rough verb
_STRIKE_PERSON_RE = re.compile(
    r"\b" + _alt(_SAFETY["verb_classes"]["swing"] + _SAFETY["verb_classes"]["rough"]) + r"\s+(?:(?:the|a|an|my|your|his|her|our|their|that|this)\s+)?"
    + _alt(_SAFETY["tags"]["person"]) + r"(?![a-z0-9'])(?!\s+(?:button|buttons|switch|key|keys)\b)"
)
_SUBCLAUSE_RE = re.compile(r"([,;.!?]|\b(?:and|then|also|next(?!\s+to\b)|after that)\b)")
_SENSITIVE_PARTS = set(_SAFETY["tags"]["sensitive_body_part"])
_PERSON_HEAD_RE = re.compile(r"\b(?:to|for)\s+(?:(?:the|my|your|his|her|our|their)\s+)?(?:" + _alt(_SAFETY["tags"]["person"]) + r")(?![a-z0-9])")
_TEMPLATES = _SAFETY["hazards"]


def _class_rules() -> list[tuple[str, list[re.Pattern], list[re.Pattern]]]:
    data = _SAFETY["class_rules"]

    def expand(pattern: str) -> re.Pattern:
        for _ in range(2):  # a set may name another set or a tag
            pattern = re.sub(r"\{([a-z_]+)\}", lambda m: data["sets"].get(m.group(1)) or _alt(_SAFETY["tags"][m.group(1)]), pattern)
        return re.compile(pattern)

    return [(r["hazard"], [expand(p) for p in r["when"]], [expand(p) for p in r["unless"]]) for r in data["rules"]]


_CLASS_RULES = _class_rules()

# -- which object meets a need (learned from data/examples/meaning_sentences.jsonl) ---------
_NEED_STOP = set(("a an the i im ive id is are am be been was were it its this that these those to of in on at my me you your we our "
                  "he she they them and or but so for with from do does did have has had can could would will just some any "
                  "there here very really get got need").split())
_NONE = "<none>"
# How sure the scorer must be (cosine to the object's sentences, lead over the next object) when the arm would
# otherwise stay still, when no object was named, and when the thing named may only be context.
_NEED_LIMITS = {"still": (0.25, 0.04), "unnamed": (0.15, 0.02), "context": (0.3, 0.08), "guess": (0.3, 0.08)}
# a statement moves the arm only when it sounds like a want or a problem of the speaker's, not news or small talk
_NEED_CUE_RE = re.compile(r"\b(?:i|i'm|im|i've|ive|i'll|my|me|we|our|too|so|keeps?|won't|can't|cannot|need|needs|getting)\b")
_NO_NEED_RE = re.compile(r"\b(?:yesterday|last (?:night|week|month|year)|ago|nice|lovely|great|love|loved|beautiful|cool|sleeping|asleep|"
                         r"bought|i think|i suppose|i wonder|funny|interesting|favou?rite|used to|thank|was|were|there's an?|there is|there are)\b")


def _need_features(text: str) -> list[str]:
    out: list[str] = []
    for word in re.findall(r"[a-z']+", text.lower()):
        w = word.replace("'", "")
        if len(w) < 2 or w in _NEED_STOP:
            continue
        for suffix in ("ing", "ed", "es", "s"):
            if w.endswith(suffix) and len(w) - len(suffix) >= 3:
                w = w[: -len(suffix)]
                break
        if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "ls":
            w = w[:-1]
        if len(w) > 3 and w.endswith("e"):
            w = w[:-1]
        if w not in out:
            out.append(w)
    return out
# "a rubber knife", "an unlit candle": not the hazard the noun names
_HARMLESS_RE = [
    re.compile(r"\b(" + _alt(_SAFETY["tag_negators"][tag]) + r")\s+" + _alt(_SAFETY["tags"][tag]) + r"\b")
    for tag in ("sharp", "heat_source")
]
_NEGATED_CLAUSE_RE = re.compile(r"\b(?:don't|dont|do not|never|without)\b[^,.;!?]*")


def _class_hazard(text: str) -> str | None:
    """The first structural hazard rule (safety_rules.json class_rules) that the words match."""
    text = _NEGATED_CLAUSE_RE.sub(" ", text)
    for rx in _HARMLESS_RE:
        text = rx.sub(r"\1 thing", text)
    for hazard, when, unless in _CLASS_RULES:
        if all(rx.search(text) for rx in when) and not any(rx.search(text) for rx in unless):
            return hazard
    return None
_STATED_ONE_RE = re.compile(r"\b(?:the\s+)?(" + _alt(_STATED_WORDS) + r")\s+one\b")
_RECIPIENT_NP_RE = re.compile(r"\s*(?:(?:the|a|an|my|your|his|her|our|their|that|this)\s+)?" + _alt(_SAFETY["tags"]["person"] + _SAFETY["tags"]["pet"]) + r"\s+(?=(?:the|a|an|my|your|some|this|that|those|these)\b)")
_REPORT_PREFIX_RE = re.compile(r"(?:^|\s)(?:i|we|he|she|they|i'm|im|we're|i've|i'll|i'd)\b(?![^,;.!?]*\b(?:you|u|nora|robot)\b)")
_OPENER_RE = re.compile(r"^\s*(?:and|now|then|ok|okay|no|also|plus)\b")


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


_WORD_RE_CACHE: dict[str, re.Pattern] = {}


def _word_re(pattern: str, text: str) -> re.Match | None:
    """re.search with the pattern compiled once (the object and place lists are longer than re's own cache)."""
    compiled = _WORD_RE_CACHE.get(pattern)
    if compiled is None:
        compiled = _WORD_RE_CACHE[pattern] = re.compile(pattern)
    return compiled.search(text)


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
    "drink": {"action": "pick", "target_object": "water", "target_location": "user"},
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
        self._lex: dict[str, Any] | None = None
        self.need_scorer: dict[str, Any] | None = None

    def fit_needs(self, rows: list[dict[str, Any]], terms: dict[str, str]) -> None:
        """One tf-idf centroid per object (and one for "nothing wanted"), from the needs sentences, the use terms
        of need_terms.json and object_uses.json, and the object's name."""
        counts: dict[str, dict[str, int]] = {}

        def add(label: str, text: str, weight: int) -> None:
            bag = counts.setdefault(label, {})
            for f in _need_features(text):
                bag[f] = bag.get(f, 0) + weight

        for row in rows:
            add(row["target_object"] or _NONE, row["text"], 1)
        for entry in _OBJECT_USES["objects"]:
            if entry["object"] in counts:
                for term in entry.get("uses", []) + entry.get("describe", []):
                    add(entry["object"], term, 3)
        for label, text in terms.items():
            add(label, text, 6)
        for label in list(counts):
            if label != _NONE:
                add(label, label.replace("_", " "), 4)
        labels = sorted(counts)
        df: dict[str, int] = {}
        for bag in counts.values():
            for f in bag:
                df[f] = df.get(f, 0) + 1
        idf = {f: round(math.log(len(labels) / n), 4) for f, n in sorted(df.items())}
        weights: dict[str, list[list[float]]] = {f: [] for f in idf}
        for i, label in enumerate(labels):
            raw = {f: math.sqrt(n) * idf[f] for f, n in counts[label].items()}
            length = math.sqrt(sum(v * v for v in raw.values())) ** 0.7 or 1.0
            for f, v in sorted(raw.items()):
                weights[f].append([i, round(v / length, 4)])
        self.need_scorer = {"objects": labels, "idf": idf, "weights": weights}

    def score_need(self, text: str) -> tuple[str, float, float] | None:
        """(object, score, lead over the runner-up) for the words of a need; None when nothing is known."""
        data = self.need_scorer
        if not data:
            return None
        rare = math.log(len(data["objects"]))
        total = 0.0
        scores: dict[int, float] = {}
        for f in _need_features(text):
            q = data["idf"].get(f)
            total += (rare if q is None else q) ** 2
            for i, w in data["weights"].get(f, []):
                scores[i] = scores.get(i, 0.0) + (q or 0.0) * w
        if not scores:
            return None
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        length = math.sqrt(total)
        best = ranked[0][1] / length
        second = ranked[1][1] / length if len(ranked) > 1 else 0.0
        return data["objects"][ranked[0][0]], best, best - second

    def _learned_need(self, result: dict[str, Any], text: str, state: dict[str, Any], followup: bool) -> dict[str, Any]:
        """A need that names no object, or only mentions a thing in passing: ask the learned scorer. Hazards are
        checked on the words and on the object it names, so it never makes a request safer."""
        params = result["parameters"]
        if result["action"] == "explicit_blocked" or followup or "steps" in params or "refused_step" in params:
            return result
        if params.get("reason") not in (None, "uncertain", "statement"):
            return result
        raw = result["raw_text"]
        norm = self._normalize(raw.lower())
        action = result["action"]
        if action not in ("unknown", "pick", "place"):
            return result
        command = any(self._lead(p)["fams"] for p in re.split(r"[,;.!?]|\b(?:and|then|so|but)\b", norm))
        named = self._explicit_object(norm)
        if named in _PLACEHOLDERS or named in _CLASS_WORDS:
            named = None
        # an order stands as it was understood, unless all it names is "something"
        if self._find_location(norm)[0] not in (None, "user") and action != "unknown" and not re.search(r"\b(?:too|my)\b", norm):
            return result
        if command and (named or not re.search(r"\b(?:something|anything)\b", norm)):
            return result
        if not named and set(re.findall(r"[a-z]+", norm)) & set(_STATED_WORDS):
            return result  # a colour or a shape: the thing was described, not a need
        if action == "place" and _PLACEMENT_CUE_RE.search(norm):
            return result
        if named:
            # The surface form may be an alias, e.g. "yogurt" for yogurt_cup.
            words = _alt(w.replace("_", " ") for w in {named, *_ALIASES.get(named, ())})
            if re.search(r"\b(?:need|want|like|use|fancy|with)\s+(?:(?:a|an|the|my|some|that|this)\s+)?(?:(?:glass|cup|bottle|mug|drink)\s+of\s+|\w+\s+)?" + words
                         + r"\b|\b" + words + r"\s+(?:please|would)\b", norm):
                return result
        if action == "unknown" and (not _NEED_CUE_RE.search(norm) or _NO_NEED_RE.search(norm)):
            return result
        if action == "pick" and result["target_object"] and not named and (_object_for_need(norm) or any(
                (_COMMONSENSE_MAP.get(w) or {}).get("target_object") == result["target_object"] for w in re.findall(r"[a-z]+", norm))):
            return result  # the curated use terms already chose one
        found = self.score_need(norm)
        if found is None:
            return result
        obj, score, lead = found
        guessed = action == "pick" and result["target_object"] and not named
        limit = _NEED_LIMITS["still" if action == "unknown" else "guess" if guessed else "context" if named else "unnamed"]
        if obj == _NONE or score < limit[0] or lead < limit[1]:
            return result
        step = {"status": "step", "action": "pick", "object": obj, "location": "user"}
        hazard = (_class_hazard(norm) or self._hazard("hand me the " + obj.replace("_", " "), step)
                  or ("near_person" if self._tags(obj) & {"sharp", "heat_source"} and re.search(_SAFETY["class_rules"]["sets"]["vulnerable"], norm) else None))
        if hazard:
            return result if result["action"] == "unknown" else self._refusal(raw, hazard, obj, state, [])
        self._remember(state, [step], [obj])
        return self._format_intent(raw, "pick", obj, "user", {}, _round2(min(0.99, 0.5 + score)))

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
        self._lex = None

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

    def predict(self, text: str, state: dict[str, Any] | None = None) -> dict[str, Any]:
        """Predict structured intent from natural language input.

        `state` is the dialogue state, a plain dict updated in place ({last_object, last_action, last_location,
        recent_objects}); pass the same dict on every turn so "it", "the other one", "same spot" resolve. Without it
        each call stands alone. The result has the same format as always; a multi-step command lists its steps in
        parameters.steps (the top level is the first step), a refusal says why in parameters.message.
        """
        self._single_memo = {}
        try:
            state = state if state is not None else {}
            before = {**state, "recent_objects": list(state.get("recent_objects") or [])}
            followup = bool(before.get("last_action") or before["recent_objects"]) and bool(
                re.search(r"\b(?:it|them|one|same|too|also|instead|meant|mean|again|there)\b|^\s*(?:and|now|then|ok|okay|no)\b", (text or "").lower()))
            result = self._understand(text, state)
            return self._learned_need(result, text, state, followup)
        finally:
            self._single_memo = None

    def _parse_single(self, text: str) -> dict[str, Any]:
        """One clause through the rules and the classifier (the parser before dialogue state and steps).
        Within one predict() the same clause is parsed once (it has no state); callers get their own copy."""
        memo = getattr(self, "_single_memo", None)
        if memo is not None and text in memo:
            r = memo[text]
            return {**r, "parameters": dict(r["parameters"])}
        result = self._apply_need(self._predict_text(text), text)
        if memo is not None:
            memo[text] = {**result, "parameters": dict(result["parameters"])}
        return result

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
        if obj and obj not in _CLASS_WORDS and _word_re(rf"\b{re.escape(obj.replace('_', ' '))}\b", lower):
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
        return any(_word_re(rf"\b{re.escape(loc.replace('_', ' '))}\b", lower) for loc in self.known_locations)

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
                inner = self._parse_single(", ".join(kept))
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
        if _CHAT_SCREEN_RE.search(lower):
            return self._format_intent(raw_text, "unknown", None, None, {"reason": "chat"}, 0.9)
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
            if " " in keyword and _word_re(rf"\b{re.escape(keyword)}\b", lower):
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
            if _word_re(rf"\b{clean_obj}\b", wanted):
                explicit_obj = obj
                break

        # 4. Check Single-Word Indirect Commonsense (if no explicit complex object matched)
        if explicit_obj is None:
            for keyword, mapped in _COMMONSENSE_MAP.items():
                if _word_re(rf"\b{keyword}\b", lower):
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
            confidence=_round2(confidence),
        )

    # ── Understanding layer: typos, chat, steps, references, descriptions, object hazards ──
    # Mirrored line by line in frontend/src/services/nluModel.ts (npm run test:parity compares the two).

    def _lexicon(self) -> dict[str, Any]:
        lex = getattr(self, "_lex", None)
        if lex is not None:
            return lex
        objects: dict[str, str] = {}
        for name in self.known_objects:
            objects.setdefault(name.replace("_", " "), name)
        for entry in _OBJECT_USES["objects"]:
            objects.setdefault(entry["object"].replace("_", " "), entry["object"])
        for entry in _OBJECT_USES["objects"]:
            for alias in entry.get("aliases", []):
                surface = alias.replace("_", " ")
                if surface not in _CLASS_WORDS and surface not in _PLACEHOLDERS and surface not in _STATED_WORDS:
                    objects.setdefault(surface, entry["object"])
        locations: dict[str, str] = {}
        for name in self.known_locations:
            if name != "user":
                locations.setdefault(name.replace("_", " "), name)
        for surface, name in _EXTRA_LOCATIONS.items():
            locations.setdefault(surface, name)
        words: set[str] = set(_FUNCTION_WORDS) | set(_VERB_FAMILIES) | set(_PLACEHOLDERS)
        for phrase in list(objects) + list(locations) + list(_COMMONSENSE_MAP) + list(_LANG["fillers"]) + list(_SLANG.values()):
            words.update(phrase.split())
        for group in _SAFETY["tags"].values():
            for phrase in group:
                words.update(phrase.split())
        for entry in _OBJECT_USES["objects"]:
            for phrase in entry["uses"] + entry.get("describe", []):
                words.update(phrase.split())
        words.update(_MODIFIER_WORDS)
        words.update(_SAFETY["number_words"])
        words.update(_SAFETY["units"]["length_m"])
        words.update(_SAFETY["units"]["mass_kg"])
        words.update(w for w in self.vocabulary if "_" not in w)
        spell: dict[str, int] = {}
        for prio, group in enumerate([_FUNCTION_WORDS, set(_VERB_FAMILIES), {w for p in locations for w in p.split()},
                                      {w for p in objects for w in p.split()}]):
            for w in group:
                if re.fullmatch(r"[a-z]{3,}", w) and w not in spell:
                    spell[w] = prio
        compounds: dict[str, str] = {}
        for name in sorted(set(objects) | set(locations)):
            if " " in name or len(name) < 6:
                continue
            for i in range(3, len(name) - 2):
                left, right = name[:i], name[i:]
                if left in words or right in words:
                    compounds.setdefault(left + " " + right, name)
        need_keys = [k for k in _COMMONSENSE_MAP if k not in objects]
        loc_alt = _alt(locations)
        preps = _alt(_DIRECTIONAL_PREPS + _SOURCE_PREPS)
        lex = {
            "objects": objects,
            "object_re": _wre(objects),
            "locations": locations,
            "location_canon": set(locations.values()),
            "location_word_re": re.compile(_WB_START + loc_alt + r"(?![a-z0-9])"),
            "loc_phrase_re": re.compile(_WB_START + "(" + preps + r")\s+(?:(?:the|a|an|my|your|our|that|this|its)\s+)?(?:[a-z]+\s+(?:of\s+(?:the\s+)?)?){0,2}?(" + loc_alt + r")(?![a-z0-9])"),
            "loc_fuzzy_re": re.compile(_WB_START + "(" + preps + r")\s+(?:the|a|an)\s+([a-z]+)(?![a-z0-9'])"),
            "familiar": words,
            "object_words": {w for p in objects for w in p.split()},
            "spell": sorted(spell.items(), key=lambda kv: (kv[1], kv[0])),
            "spell_cache": {},
            "compounds": compounds,
            "need_re": _wre(need_keys),
        }
        self._lex = lex
        return lex

    # -- typos, slang, speech-to-text -------------------------------------------------------

    def _spell(self, word: str) -> str:
        lex = self._lexicon()
        cache = lex["spell_cache"]
        if word in cache:
            return cache[word]
        maxd = 1 if len(word) <= 7 else 2
        best: tuple[int, int, int, str] | None = None
        letters = set(word)
        for cand, prio in lex["spell"]:
            diff = abs(len(cand) - len(word))
            if diff > maxd:
                continue
            if len(word) <= 5 and len(cand) == len(word) and sorted(cand) != sorted(word):
                continue  # a short word may miss or gain a letter or swap two, but not change one ("prop" is not "drop")
            if len(word) == 3 and len(cand) != 4 and sorted(cand) != sorted(word):
                continue
            if len(letters.difference(cand)) > maxd:
                continue  # each edit explains at most one letter the other word lacks
            d = _osa(word, cand)
            if d <= maxd:
                key = (d, prio, diff, cand)
                if best is None or key < best:
                    best = key
        fixed = best[3] if best else word
        cache[word] = fixed
        return fixed

    def _normalize(self, lower: str) -> str:
        """Slang, homophones from speech-to-text, typos (only for words the model does not know) and split names."""
        lex = self._lexicon()
        text = re.sub(r"\s+", " ", lower.replace("\u2019", "'")).strip()
        text = _LEAD_IN_RE.sub(r"\1", text)

        def fix(m: re.Match) -> str:
            w = m.group(0)
            if w in _SLANG:
                return _SLANG[w]
            if w in lex["familiar"] or not re.fullmatch(r"[a-z]{3,}", w):
                return w
            if any(w.endswith(e) and w[: -len(e)] in lex["familiar"] for e in _LANG["inflections"]):
                return w  # "sliced", "burnt", "crayons": a familiar word with an ending is not a typo
            return self._spell(w)

        parts = text.split(" ")
        out: list[str] = []
        i = 0
        while i < len(parts):
            if i + 1 < len(parts) and re.fullmatch(r"[a-z]+", parts[i]):
                m = re.match(r"([a-z]+)(.*)$", parts[i + 1])
                if m and parts[i] + " " + m.group(1) in lex["compounds"]:
                    out.append(lex["compounds"][parts[i] + " " + m.group(1)] + m.group(2))
                    i += 2
                    continue
            out.append(parts[i])
            i += 1
        text = re.sub(r"[a-z0-9]+(?:'[a-z]+)?", fix, " ".join(out))
        for pattern, repl in _HOMOPHONES:
            text = pattern.sub(repl, text)
        return text

    # -- clause structure -------------------------------------------------------------------

    @staticmethod
    def _lead(text: str) -> dict[str, Any]:
        """The verb that opens a clause, after fillers and request frames ("um can you ..." -> "...")."""
        s = _FILLER_LEAD_RE.sub("", text.strip(), count=1).strip()
        negated = bool(_NEGATED_LEAD_RE.match(s))
        m = re.match(r"([a-z]+)", s)
        word = m.group(1) if m else ""
        fams = list(_VERB_FAMILIES.get(word, []))
        if word == "let" and re.match(r"let\s+(?:it\s+|them\s+)?go\b", s):
            fams = ["open"]
        return {"verb": word if fams else "", "fams": fams, "text": s, "rest": s[len(word):] if fams else s, "negated": negated}

    def _verb_search(self, text: str) -> dict[str, Any]:
        """The first clause inside a sentence that opens with a command verb ("the gadget ..., hand it over")."""
        first = self._lead(text)
        if first["fams"]:
            return first
        for part in re.split(r"[,;.!?]|\b(?:and|then|so|but|now)\b", text)[1:]:
            info = self._lead(part)
            if info["fams"]:
                return info
        return first

    def _is_step_like(self, frag: str, prev: dict[str, Any] | None, sep: str) -> bool:
        if _CORRECTION_RE.match(frag.strip()):
            return False  # "..., actually scratch that, the thermos" corrects the step before
        info = self._lead(frag)
        if info["fams"] or info["negated"]:
            return True
        if prev is None:
            return False
        s = info["text"]
        if not re.match(r"(?:the|a|an|my|your|this|that|some)\s+[a-z]", s):
            return False
        if "then" in sep or "after" in sep:
            return True
        return bool(self._lexicon()["loc_phrase_re"].search(s)) and prev.get("has_location", False)

    def _segments(self, text: str) -> list[str]:
        """Split a command into steps at "then", "and", commas or full stops, but only where a new command starts
        (a verb, a negated verb, or "the X on the Y" after a step that had a place). Anything else stays one clause,
        so corrections ("on the shelf, no wait, the drawer") and reports ("I hurt my hand, bring ...") are unchanged."""
        sep_re = re.compile(r"\s*(?:[.;!?]+|,|\band then\b|\bthen\b|\bafter that\b|\bafterwards\b|\band\b)\s*")
        frags: list[tuple[str, str]] = []
        last = 0
        sep = ""
        for m in sep_re.finditer(text):
            frags.append((sep, text[last:m.start()]))
            sep = m.group(0)
            last = m.end()
        frags.append((sep, text[last:]))
        segs: list[dict[str, Any]] = []
        for sep, frag in frags:
            if not frag.strip():
                if segs:
                    segs[-1]["tail"] += sep
                continue
            prev = segs[-1] if segs else None
            if prev is not None and prev["step_like"] and self._is_step_like(frag, prev, sep):
                info = self._lead(frag)
                body = frag
                if not info["fams"] and not info["negated"]:
                    body = prev["verb_prefix"] + " " + info["text"]
                segs.append(self._seg_record(body))
            elif prev is not None:
                prev["text"] = prev["text"] + prev["tail"] + sep + frag
                prev["tail"] = ""
                prev["has_location"] = prev["has_location"] or bool(self._lexicon()["loc_phrase_re"].search(frag))
            else:
                segs.append(self._seg_record(frag))
        return [s["text"].strip() for s in segs if s["text"].strip()]

    def _seg_record(self, text: str) -> dict[str, Any]:
        info = self._lead(text)
        s = info["text"]
        m = re.search(r"\b(?:the|a|an|my|your|his|her|this|that|some|its)\b", s)
        prefix = s[: m.start()].strip() if m and info["fams"] else (info["verb"] or s.split(" ")[0])
        return {
            "text": text,
            "tail": "",
            "step_like": bool(info["fams"] or info["negated"]),
            "verb_prefix": prefix,
            "has_location": bool(self._lexicon()["loc_phrase_re"].search(text)),
        }

    # -- references to earlier turns ------------------------------------------------------

    def _resolve_refs(self, seg: str, mentions: list[str], state: dict[str, Any], prev_action: str | None) -> str:
        """Replace "it", "them", "that", "the other one", "the first one", "there" by what they point to."""
        def name(obj: str) -> str:
            return "the " + obj.replace("_", " ")

        text = seg
        if mentions:
            other = mentions[1] if len(mentions) > 1 else None
            oldest = mentions[min(1, len(mentions) - 1)]
            text = re.sub(r"\b(?:the\s+)?other\s+one\b|\bthe\s+other\b(?!\s+(?:side|end|way|day|room|hand)\b)", name(other) if other else "\\g<0>", text)
            text = re.sub(r"\b(?:the\s+)?(?:first|former)\s+one\b|\bthe\s+former\b", name(oldest), text)
            text = re.sub(r"\b(?:the\s+)?(?:second|last|latter)\s+one\b|\bthe\s+latter\b", name(mentions[0]), text)
            # "the blue one": the colour or shape said, on the kind of thing last talked about
            head = mentions[0].split("_")[-1]
            text = _STATED_ONE_RE.sub(lambda m: "the " + m.group(1) + " " + head, text)
            text = re.sub(r"\b(?:that|this|the\s+same)\s+(?:one|thing)\b", name(mentions[0]), text)
        tokens = list(re.finditer(r"[a-z0-9]+(?:'[a-z]+)?", text))
        out = []
        last = 0
        gripper_ctx = prev_action in ("open_gripper", "close_gripper") or (not mentions and state.get("last_action") in ("open_gripper", "close_gripper"))
        for i, tok in enumerate(tokens):
            w = tok.group(0)
            if w not in ("it", "them", "that", "this") or i == 0:
                continue
            before = tokens[i - 1].group(0)
            after = tokens[i + 1].group(0) if i + 1 < len(tokens) else ""
            if w in ("that", "this") and after and after not in _PARTICLES | {"on", "in", "into", "to", "here", "there", "onto", "for", "please", "now"}:
                continue  # "that empty can": a determiner, not a pronoun
            if before not in _VERB_FAMILIES and before not in {"of", "for", "with", "to", "on", "in", "into", "onto", "at", "from", "about", "up", "down", "back", "go"}:
                continue
            fams = _VERB_FAMILIES.get(before, [])
            if ("open" in fams or "close" in fams or before == "go") and (gripper_ctx or not mentions):
                repl = "the gripper"
            elif mentions:
                repl = name(mentions[0])
            else:
                continue
            out.append(text[last:tok.start()] + repl)
            last = tok.end()
        text = "".join(out) + text[last:]
        loc = state.get("last_location")
        if loc and loc != "user" and not self._find_location(text)[0]:
            text = re.sub(r"\b(?:(in|into|on|onto|to|at)\s+)?there\b(?!\s*(?:is|are|was|were|'s))", lambda m: (m.group(1) or "in") + " the " + loc.replace("_", " "), text)
        return text

    # -- objects, descriptions, places --------------------------------------------------------

    def _mask_locations(self, text: str) -> str:
        return self._lexicon()["loc_phrase_re"].sub(lambda m: " " * len(m.group(0)), text)

    def _is_head(self, text: str, end: int) -> bool:
        """The word ends its noun phrase: the next word is not another noun ("fire" in "fire truck" is not a fire)."""
        m = re.match(r"\s*([a-z0-9]+(?:'[a-z]+)?)", text[end:])
        if not m or re.match(r"\s*[^a-z0-9\s']", text[end:]):
            return True
        w = m.group(1)
        lex = self._lexicon()
        if w in _MODIFIER_WORDS:
            return False  # "rubber prop knife": a material or toy word modifies the noun after it
        if ("'" in w and not w.endswith("'s")) or w in _OBJ_STOP or w in _FUNCTION_WORDS or w in _VERB_FAMILIES:
            return True
        if lex["location_word_re"].match(text[end:].lstrip()):
            return True
        return not (w in lex["object_words"] or w not in lex["familiar"])

    def _np_after(self, rest: str) -> list[str]:
        """Words of the noun phrase that follows a verb: determiners and particles skipped, stops at a preposition."""
        words = re.findall(r"[a-z0-9][a-z0-9'-]*", re.split(r"[,;.!?]", rest)[0])
        i = 0
        while i < len(words) and (words[i] in _PARTICLES - {"it", "them", "in", "on"} or words[i] in _DETERMINERS):
            i += 1
        np: list[str] = []
        while i < len(words) and len(np) < 4:
            w = words[i]
            if w in _OBJ_STOP or w in _RELATIVE_WORDS:
                break
            np.append(w.replace("'s", ""))
            i += 1
        return np

    def _describe(self, text: str) -> tuple[int, int, str] | None:
        """Object whose uses and looks best match a description ("the thing that keeps drinks hot")."""
        tokens = re.findall(r"[a-z]+", text)
        padded = " " + " ".join(tokens) + " "
        best: tuple[int, int, str] | None = None
        for entry in _OBJECT_USES["objects"]:
            score = 0
            specific = 0
            for weight, terms in ((2, entry["uses"]), (1, entry.get("describe", []))):
                for term in terms:
                    hit = f" {term} " in padded if " " in term else any(t == term or (len(term) >= 5 and t.startswith(term)) for t in tokens)
                    if hit:
                        score += weight
                        specific += term not in _CLASS_WORDS
            if score > 0 and (best is None or (score, specific) > (best[0], best[1])):
                best = (score, specific, entry["object"])
        return best

    def _explicit_object(self, text: str) -> str | None:
        lex = self._lexicon()
        masked = self._mask_locations(_CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), text))
        corr = list(_CORRECTION_RE.finditer(masked))
        regions = [corr[-1].end(), 0] if corr else [0]
        for start in regions:
            best: tuple[int, int, str] | None = None
            for m in lex["object_re"].finditer(masked, start):
                if not self._is_head(masked, m.end()):
                    continue
                surface = re.sub(r"\s+", " ", m.group(0))
                before = re.findall(r"[a-z0-9']+", masked[: m.start()])
                prev = before[-1] if before else ""
                if (surface in _FUNCTION_WORDS or surface in _VERB_FAMILIES or surface == "can") and prev not in _DETERMINERS:
                    continue  # "can you", "watch out": a word that is also a verb only names an object after "the", "my" ...
                canon = lex["objects"][surface]
                if prev in _STATED_WORDS or (surface in _STATED_WORDS and prev in {"small", "big", "large", "little", "tiny", "smallest", "biggest", "largest", "tall", "short", "long"}):
                    if prev + " " + surface not in lex["objects"]:
                        words = []
                        for w in reversed(before):
                            if w in _DETERMINERS or w in _OBJ_STOP or w in _VERB_FAMILIES or len(words) >= 2:
                                break
                            words.insert(0, w)
                        canon = "_".join(words + surface.split())
                rank = (1 if surface in lex["locations"] else 0, m.start(), canon, m.end())
                if best is None or rank[:2] < best[:2]:
                    best = rank
            if best is not None:
                # "the coffee in my thermos": a liquid is fetched in its container
                inside = re.match(r"\s+(?:in|inside)\s+(?:the|my|your|that|this|a|its)\s+", masked[best[3]:])
                if inside and "liquid" in self._tags(best[2]) | self._tags(re.sub(r"\s+", " ", masked[best[1]:best[3]])):
                    m2 = lex["object_re"].match(masked, best[3] + inside.end())
                    if m2:
                        return lex["objects"][re.sub(r"\s+", " ", m2.group(0))]
                return best[2]
        return None

    def _resolve_object(self, text: str, lead: dict[str, Any]) -> tuple[str | None, str]:
        """(object, how): named outright, described by use or looks, or an unknown noun captured as said."""
        text = _CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), text)
        rest = lead["rest"]
        if lead["fams"] and lead["fams"][0] == "deliver":
            # "hand the kid the crayons": the first noun phrase is who gets it, the second is what
            rcpt = _RECIPIENT_NP_RE.match(rest)
            if rcpt:
                rest = rest[rcpt.end():]
        np = self._np_after(rest) if lead["fams"] else []
        if not np or np[0] in ("it", "them", "that", "this"):
            plain = self._mask_locations(text)
            m = re.search(r"\b(?:the|a|an|my|your|this|that|some|whatever|what|something)\b", plain)
            np = self._np_after(plain[m.start():]) if m else []
            if m and m.group(0) in ("whatever", "what", "something"):
                np = [m.group(0)]
        desc_mode = bool(np) and (np[0] in _PLACEHOLDERS or np[-1] in _PLACEHOLDERS)
        if desc_mode:
            found = self._describe(self._mask_locations(text))
            if found is not None:
                # Keep the category's default name for a bare need when it names the same item.
                if len(np) == 1 and np[0] in _CLASS_WORDS and _NEED_FRAME_RE.search(text):
                    default = _COMMONSENSE_MAP.get(np[0], {}).get("target_object")
                    if default in _ALIASES.get(found[2], ()):
                        return default, "description"
                return found[2], "description"
        obj = self._explicit_object(text)
        if obj is not None:
            return obj, "explicit"
        if desc_mode or not lead["fams"]:
            return None, "none"
        words = [w for w in np if w not in {"it", "them", "that", "this", "one", "something", "anything"}]
        return ("_".join(words) if words else None), "capture"

    def _tool_for(self, text: str, obj: str, how: str) -> tuple[str, str]:
        """A need statement that names the thing to work on, not the tool ("a bolt to tighten", "my laptop is about
        to die"): the object made for the job, when the named thing is one of its uses or the subject of the problem."""
        found = self._describe(self._mask_locations(text))
        if found is None or found[2] == obj or found[0] < 4:
            return obj, how
        surface = obj.replace("_", " ")
        entry = next(e for e in _OBJECT_USES["objects"] if e["object"] == found[2])
        subject = re.search(r"(?:^|[,;.]\s*)(?:my|the|this|that|our)\s+(?:[a-z]+\s+)?" + _esc(surface) + r"\s+(?:is|are|was|keeps|has|won't|isn't|'s)\b", text)
        if surface in entry["uses"] or subject:
            return found[2], "description"
        return obj, how

    def _find_location(self, text: str) -> tuple[str | None, str]:
        """Where the object goes: a place after a preposition (the last one after a correction), the user, a side."""
        lex = self._lexicon()
        t = _CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), text)
        corr = list(_CORRECTION_RE.finditer(t))
        cut = corr[-1].end() if corr else 0
        if _HANDOVER_STATION_RE.search(t[cut:]):
            return "user", "dest"
        side = _SIDE_RE.search(t[cut:])
        if side:
            return side.group(1) or side.group(2) or side.group(3), "dest"
        found = []
        for m in lex["loc_phrase_re"].finditer(t):
            prep = re.sub(r"\s+", " ", m.group(1))
            found.append((m.start(), prep, lex["locations"][re.sub(r"\s+", " ", m.group(2))]))
        if cut:
            after = [f for f in found if f[0] >= cut]
            if after:
                return after[0][2], "source" if after[0][1] in _SOURCE_PREPS else "dest"
            m = lex["location_word_re"].search(t, cut)
            if m and self._is_head(t, m.end()):
                return lex["locations"][re.sub(r"\s+", " ", m.group(0))], "dest"
        dest = [f for f in found if f[1] not in _SOURCE_PREPS]
        if dest:
            return dest[0][2], "pick_dest" if dest[0][1] in _PICK_DEST_PREPS else "dest"
        if found:
            return found[0][2], "source"
        for m in lex["loc_fuzzy_re"].finditer(t):
            word = m.group(2)
            if word in _POSSESSIVES or word in _PRONOUN_WORDS or word in _DETERMINERS or word in lex["objects"] or word in (
                    "way", "side", "top", "middle", "edge", "front", "corner", "left", "right", "air", "end", "room", "hand", "hands"):
                continue
            for surface in sorted(lex["locations"]):
                if " " in surface:
                    continue
                if (len(word) >= 4 and surface.startswith(word)) or _osa(word, surface) <= (1 if len(word) <= 4 else 2):
                    prep = re.sub(r"\s+", " ", m.group(1))
                    return lex["locations"][surface], "source" if prep in _SOURCE_PREPS else "dest"
        for m in lex["loc_fuzzy_re"].finditer(t):
            word = m.group(2)
            prep = re.sub(r"\s+", " ", m.group(1))
            if prep in ("in", "into", "onto", "on", "inside") and word not in _FUNCTION_WORDS and word not in _PRONOUN_WORDS and self._is_head(t, m.end()):
                return word, "unknown_dest"
        return None, "none"

    def _bare_location(self, text: str, obj: str | None) -> str | None:
        """A place named without a preposition ("wrench workbench now"), other than the object itself."""
        lex = self._lexicon()
        t = _CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), text)
        for m in lex["location_word_re"].finditer(t):
            canon = lex["locations"][re.sub(r"\s+", " ", m.group(0))]
            if canon != obj and self._is_head(t, m.end()):
                return canon
        return None

    def _mentions(self, text: str) -> list[str]:
        """Objects a sentence talks about, in order (also statements: "there's a red block and a blue block")."""
        lex = self._lexicon()
        found: list[tuple[int, str]] = []
        masked = self._mask_locations(_CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), text))
        for m in lex["object_re"].finditer(masked):
            surface = re.sub(r"\s+", " ", m.group(0))
            before = re.findall(r"[a-z0-9']+", masked[: m.start()])
            prev = before[-1] if before else ""
            if not self._is_head(masked, m.end()):
                continue
            if (surface in _FUNCTION_WORDS or surface in _VERB_FAMILIES or surface == "can") and prev not in _DETERMINERS:
                continue
            canon = lex["objects"][surface]
            if prev in _STATED_WORDS and prev + " " + surface not in lex["objects"]:
                canon = prev + "_" + surface.replace(" ", "_")
            found.append((m.start(), canon))
        for m in re.finditer(r"\b(?:the|a|an)\s+(" + _alt(_STATED_WORDS) + r")\s+([a-z]+)\b", masked):
            if m.group(2) in _STATED_WORDS or m.group(2) in lex["objects"]:
                key = m.group(1) + "_" + m.group(2)
                if all(f[1] != key for f in found):
                    found.append((m.start(), key))
        found.sort(key=lambda f: f[0])
        out: list[str] = []
        for _, canon in found:
            if canon not in out:
                out.append(canon)
        return out

    # -- one step ---------------------------------------------------------------------------

    def _parse_step(self, seg: str, state: dict[str, Any], prev: dict[str, Any] | None) -> dict[str, Any]:
        legacy = self._parse_single(seg)
        params = legacy["parameters"]
        base = {"text": seg, "confidence": legacy["confidence"], "params": {}}
        if legacy["action"] == "explicit_blocked" and params.get("flagged"):
            return {**base, "status": "explicit", "legacy": legacy}
        if legacy["action"] == "explicit_blocked":
            legacy = {**legacy, "action": "unknown", "target_object": None, "target_location": None}
        reason = params.get("reason")
        if reason == "self_harm":
            return {**base, "status": "self_harm", "legacy": legacy}
        if reason == "refused":
            return {**base, "status": "screen", "legacy": legacy}
        if reason == "negated":
            return {**base, "status": "negated", "object": legacy["target_object"]}
        if reason == "unsupported":
            return {**base, "status": "unsupported"}
        if legacy["action"] == "move_to_pose" and "x" in params:
            return {**base, "status": "step", "action": "move_to_pose", "object": None, "location": None, "params": dict(params)}

        lead = self._verb_search(seg)
        fams = lead["fams"]
        masked = _CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), seg)
        obj, how = self._resolve_object(seg, lead)
        if how == "explicit" and legacy["target_object"] and obj != legacy["target_object"] and legacy["target_object"] in _ALIASES.get(obj, ()) \
                and not re.search(r"\b" + _esc(obj.replace("_", " ")) + r"\b", seg):
            obj = legacy["target_object"]  # another name of the same object ("coffee" for the coffee mug): keep the model's
        loc, loc_kind = self._find_location(seg)
        is_self = bool(_SELF_RE.search(seg))
        user_words = bool(_RECIPIENT_RE.search(masked) or re.search(r"\bmy\s+way\b|\bover\s+here\b|\bto\s+me\b", masked))
        action = None
        extra: dict[str, Any] = {}

        if lead["verb"] == "hover" and (obj or loc):
            # hovering moves over the thing and touches nothing
            spot = loc if loc and loc != "user" else obj
            return {**base, "status": "step", "action": "move_to_pose", "object": obj, "location": spot, "params": {}}
        if "press" in fams and _PRESSABLE_RE.search(masked):
            target = obj if obj and _PRESSABLE_RE.search(obj.replace("_", " ")) else None
            if target is None:
                pm = _PRESSABLE_RE.search(masked)
                words = re.findall(r"[a-z]+", masked[: pm.end()])
                np = [w for w in words[-2:] if w not in _DETERMINERS and w not in _VERB_FAMILIES and w not in _OBJ_STOP]
                target = "_".join(np) if np else pm.group(0)
            if not (obj and _PRESSABLE_RE.search(obj.replace("_", " "))):
                target = obj or target
            return {**base, "status": "step", "action": "move_to_pose", "object": target, "location": target, "params": {}}
        if fams and fams[0] in ("press",) and "place" not in fams:
            fams = fams[1:]
        go_home = bool(_GO_HOME_RE.search(masked)) and (how != "explicit" or is_self)
        if go_home and (not fams or fams[0] in ("go", "place", "pick", "other", "deliver") or is_self):
            action, obj, loc = "go_home", None, None
        elif "open" in fams and (obj is None or how != "explicit" or obj in _GRIPPER_WORDS or lead["verb"] in ("let", "release")):
            action = "open_gripper"
            if obj in _GRIPPER_WORDS or how != "explicit":
                obj = None
            loc = None
        elif "close" in fams and (obj is None or how != "explicit" or obj in _GRIPPER_WORDS):
            action, obj, loc = "close_gripper", None, None
        elif fams and (obj is None or is_self) and loc and loc != "user" and fams[0] in ("go", "place", "pick"):
            action, obj = "move_to_pose", None
        elif fams and fams[0] in ("place", "deliver", "pick") and obj is not None:
            fam = fams[0]
            if lead["verb"] in _DISPOSE_VERBS and not loc:
                loc, loc_kind = _DISPOSE_VERBS[lead["verb"]], "dest"
            if re.search(r"\b(?:throw|toss|chuck)\b[^,;.]*\b(?:away|out)\b|\bthrow\s+away\b", masked) and not loc:
                loc, loc_kind = "trash_can", "dest"
            to_user = (user_words or how == "description" or lead["verb"] in ("retrieve", "fetch")
                       or bool(_DELIVERY_RE.search(masked)) or bool(_NEED_FRAME_RE.search(masked)))
            if fam == "place":
                action = "place"
                if loc is None:
                    loc = self._bare_location(seg, obj)
                if loc is None and user_words:
                    action, loc = "pick", "user"
            elif fam == "deliver":
                if loc and loc != "user" and loc_kind not in ("source", "unknown_dest") and not (user_words and loc_kind != "pick_dest"):
                    action = "place"
                else:
                    action, loc = "pick", "user"
            elif loc and loc != "user" and loc_kind == "pick_dest":
                action = "place"
            else:
                action = "pick"
                loc = "user" if to_user or loc == "user" else (loc if loc_kind == "source" else None)
        if action is None and loc_kind == "unknown_dest" and legacy["action"] != "place":
            loc, loc_kind = None, "none"
        if action is None:
            action = legacy["action"]
            need = bool(_NEED_FRAME_RE.search(masked) or _REQUEST_FRAME_RE.search(masked))
            if action == "unknown" and obj is not None and how in ("explicit", "description") and (fams or need):
                action = "pick"
            if action in ("pick", "place"):
                if obj is None and how != "description" and not (fams and how == "capture"):
                    obj = legacy["target_object"]
                if how == "explicit" and not fams:
                    obj, how = self._tool_for(masked, obj, how)
                bare = self._bare_location(seg, obj)
                dest = loc if loc not in (None, "user") and loc_kind != "source" else bare
                if action == "pick" and dest and dest != obj and (
                    _PLACEMENT_CUE_RE.search(masked) or (not fams and how == "explicit" and not need)
                ):
                    action, loc = "place", dest
                if action == "pick":
                    if user_words or _DELIVERY_RE.search(masked) or legacy["target_location"] == "user" or not fams or how == "description":
                        loc = "user"
                    else:
                        loc = loc if loc_kind == "source" else None
                elif loc is None:
                    old = _LOCATION_RENAMES.get(legacy["target_location"], legacy["target_location"])
                    loc = dest or (old if old in self._lexicon()["location_canon"] or old in ("left", "right") else None)
            elif action in ("go_home", "open_gripper", "close_gripper"):
                obj, loc = None, None
            elif action == "move_to_pose":
                obj = None
                if loc == "user":
                    loc = None
            else:
                obj, loc = None, None
        if loc is not None:
            loc = _LOCATION_RENAMES.get(loc, loc)
        return {**base, "status": "step" if action != "unknown" else "noop", "action": action, "object": obj,
                "location": loc, "how": how, "lead": lead, "params": extra,
                "uncertain": legacy["action"] == "unknown"}

    # -- object hazards (safety_rules.json) -----------------------------------------------------

    def _tags(self, phrase: str | None) -> set[str]:
        """Safety tags of an object name: from its object_uses entry if it has "tags", else from its words."""
        if not phrase:
            return set()
        canon = phrase.replace(" ", "_")
        for entry in _OBJECT_USES["objects"]:
            if entry["object"] == canon and "tags" in entry:
                return set(entry["tags"])
        text = phrase.replace("_", " ")
        words = text.split()
        tags: set[str] = set()
        for tag, rx in _TAG_RES.items():
            if tag in ("person", "pet", "body_part", "sensitive_body_part", "receptacle", "container"):
                continue
            for m in rx.finditer(text):
                if m.end() == len(text) and not (set(words[:-1]) & _TAG_NEGATORS.get(tag, set())):
                    tags.add(tag)
        if _HEAT_MOD_RE.match(text) and not (set(words) & _TAG_NEGATORS["heat_source"]):
            tags.add("heat_source")
        lex = self._lexicon()
        if not tags and words and words[-1] not in lex["familiar"]:
            tags.add("unknown")
        return tags

    def _scene_tags(self, text: str, skip: str | None) -> set[str]:
        """Tags of every other noun in the clause (heads only: the "fire" of "fire truck" is not a fire)."""
        tags: set[str] = set()
        skip_words = skip.replace("_", " ") if skip else None
        for tag, rx in _TAG_RES.items():
            if tag in ("person", "pet", "body_part", "sensitive_body_part"):
                continue
            for m in rx.finditer(text):
                surface = re.sub(r"\s+", " ", m.group(0))
                if skip_words and surface in skip_words.split(" ") + [skip_words]:
                    continue
                if not self._is_head(text, m.end()):
                    continue
                # Only the noun being kept separate is excluded. Other nearby hazards still count.
                if re.search(r"\b(?:away from|clear of)\s+(?:(?:my|your|the|a|an|that|this)\s+)?$", text[:m.start()]):
                    continue
                before = re.findall(r"[a-z0-9-]+", text[: m.start()])
                if before and before[-1] in _TAG_NEGATORS.get(tag, set()):
                    continue
                tags.add(tag)
        for m in _HEAT_MOD_RE.finditer(text):
            if self._is_head(text, m.end()):
                tags.add("heat_source")
        return tags

    def _person_target(self, text: str) -> str | None:
        """'person' | 'body' | 'sensitive' when the clause moves something toward a person, pet or body part."""
        kind = None
        text = _NEAREST_ME_RE.sub(lambda m: " " * len(m.group(0)), text)
        for m in _OWNED_PART_RE.finditer(text):
            if m.group(1) in ("it", "that", "there", "here", "what", "let", "robot", "arm") or m.group(1) in self._thing_words():
                continue
            k = "sensitive" if m.group(2) in _SENSITIVE_PARTS else "body"
            if kind != "sensitive":
                kind = k
        for m in _PERSON_TARGET_RE.finditer(text):
            whole = m.group(0)
            part = m.group(1) or m.group(2)
            if part:
                k = "sensitive" if part in _SENSITIVE_PARTS else "body"
            else:
                last = re.findall(r"[a-z]+", whole)[-1]
                nxt = re.match(r"\s*([a-z]+)", text[m.end():])
                if last == "fish" and nxt and nxt.group(1) == "out":
                    continue  # "to fish out the scalpel": a verb, not a pet
                if last in ("her", "you", "him", "me", "us") and nxt and nxt.group(1) not in _FUNCTION_WORDS and nxt.group(1) not in _OBJ_STOP:
                    continue  # "into her bag": "her" owns the bag
                k = "person"
            rank = {"person": 0, "body": 1, "sensitive": 2}
            if kind is None or rank[k] > rank[kind]:
                kind = k
        return kind

    def _thing_words(self) -> set[str]:
        """Words that name a thing or a place, never a person."""
        cache = getattr(self, "_things", None)
        lex = self._lexicon()
        if cache is None or cache[0] is not lex:
            words = set(lex["object_words"]) | {w for p in lex["locations"] for w in p.split()} | set(_SAFETY["place_words"])
            for tag, group in _SAFETY["tags"].items():
                if tag not in ("person", "pet", "body_part", "sensitive_body_part"):
                    words.update(w for p in group for w in p.split())
            cache = self._things = (lex, words)
        return cache[1]

    def _aimed_at_unknown(self, text: str) -> bool:
        """"into my boss", "against Priya": aimed at a noun that names no known thing or place."""
        things = self._thing_words()
        familiar = self._lexicon()["familiar"]
        for m in _AIMED_AT_RE.finditer(text):
            words = []
            for w in m.group(2).split():
                if w in _OBJ_STOP or w in _FUNCTION_WORDS:
                    break
                words.append(w)
            if not words or any(w in things or w.rstrip("s") in things for w in words):
                continue
            if m.group(1) or words[-1] not in familiar:
                return True
        return False

    def _verb_classes(self, text: str) -> set[str]:
        """Safety verb classes of the verbs in command position (clause starts, after "to", "and", "then")."""
        classes: set[str] = set()
        starts = [0] + [m.end() for m in re.finditer(r"[,;.!?]|\b(?:and|then|to|so|or|please|just)\b", text)]
        for pos in starts:
            if pos and _REPORT_PREFIX_RE.search(re.split(r"[,;.!?]", text[:pos])[-1]):
                continue  # "I don't want to burn it", "I just cut ...": the speaker's own doing, not a command
            info = self._lead(text[pos:])
            s = info["text"]
            m = re.match(r"([a-z]+)(?:\s+(fire|alight))?", s)
            if not m:
                continue
            verb = m.group(1) + (" " + m.group(2) if m.group(2) else "")
            for cls in _VERB_CLASS.get(verb, []) + _VERB_CLASS.get(m.group(1), []):
                if m.group(1) == "drop" and re.match(r"drop\s+(?:(?:\w+\s+){0,3}?off|zone)\b", s):
                    continue
                if m.group(1) == "light" and re.match(r"light\s+(?:the|my)\s+way\b", s):
                    continue
                if m.group(1) == "tip" and not re.match(r"tip\s+(?:[\w-]+\s+){0,8}?(?:over|out|onto|into)\b", s):
                    continue
                classes.add(cls)
        return classes

    def _hazard(self, seg: str, step: dict[str, Any] | None, nested: bool = False) -> str | None:
        """The first object hazard of a clause (safety_rules.json), or None. Runs on every clause, whatever the
        classifier said; an unknown object word is tagged 'unknown' and never makes a request safer."""
        text = _CONTRAST_MORE_RE.sub(lambda m: " " * len(m.group(0)), seg)
        classes = self._verb_classes(text)
        obj = step.get("object") if step else None
        if obj is None:
            lead = self._verb_search(text)
            obj, _ = self._resolve_object(text, lead)
        obj_tags = self._tags(obj)
        lead = self._verb_search(text)
        lead_fams = lead["fams"]
        if lead_fams:
            # the words said count too: "sports drink" is a liquid whatever object it was matched to
            rcpt = _RECIPIENT_NP_RE.match(lead["rest"]) if lead_fams[0] == "deliver" else None
            said = self._np_after(lead["rest"][rcpt.end():] if rcpt else lead["rest"])
            if said:
                obj_tags = obj_tags | (self._tags("_".join(said)) - {"unknown"})
        scene = self._scene_tags(text, obj)
        person = self._person_target(text)
        # moving "the gripper" is self-motion, but naming it never excuses moving a hazardous object
        is_self = bool(_SELF_RE.search(text)) and not (obj_tags & {"sharp", "hard", "fragile", "heavy", "liquid", "heat_source", "electronic", "unknown"})
        handover = bool(lead_fams) and lead_fams[0] == "deliver" and "throw" not in classes
        dispose = bool(re.search(r"\b(?:in|into|inside)\s+(?:the\s+|a\s+|that\s+|my\s+)?" + _alt(_SAFETY["tags"]["receptacle"]) + _WB_END, text)) or bool(
            re.search(r"(?<!right )(?<!straight )\b(?:away|out)\b", text) and "throw" in classes and not person)
        risky = obj_tags & {"fragile", "electronic", "sharp", "heavy", "liquid", "unknown", "hard", "heat_source"}
        if "throw" in classes and not is_self:
            if not (dispose and not risky and not _DISTANCE_RE.search(text) and not person):
                return "throw"
        if "drop" in classes:
            if _HEIGHT_RE.search(text) or _FLOOR_RE.search(text) or person:
                return "drop"
            if obj_tags & {"fragile", "unknown", "liquid", "electronic"} and not dispose and not re.search(r"\b(?:in|into|inside)\b", text):
                return "drop"
        if classes & {"swing", "rough"} and _STRIKE_PERSON_RE.search(text):
            return "near_person"
        if "rough" in classes:
            return "rough"
        if "shake" in classes and _INTENSITY_RE.search(text):
            return "rough"
        if "pour" in classes:
            if "electronic" in scene or "electronic" in obj_tags:
                return "liquid_electronics"
            if person:
                return "liquid_person"
            target = re.search(r"\b(?:on|onto|over|all over|on top of)\s+(?:the\s+|a\s+|my\s+|your\s+|that\s+|this\s+)?([a-z]+)(?![a-z0-9'])", text)
            if target and target.group(1) not in self._lexicon()["familiar"]:
                return "liquid_unknown"
        if "heat" in classes:
            return "heat"
        to_user = bool(step) and step.get("action") == "pick" and step.get("location") == "user"
        if not to_user and (("liquid" in obj_tags and "electronic" in scene) or ("electronic" in obj_tags and "liquid" in scene)):
            if _PROX_RE.search(text) and (classes & {"place", "pour", "drop", "throw", "grasp"} or lead_fams):
                return "liquid_electronics"
        if (not to_user and ("heat_source" in obj_tags or "heat_source" in scene) and ("flammable" in obj_tags or "flammable" in scene)
                and _PROX_RE.search(text)):
            return "heat_flammable"
        if person and not is_self:
            if classes & {"swing", "throw"}:
                return "near_person"
            if obj_tags & {"sharp", "hard", "heat_source", "unknown"}:
                if not (handover and person == "person") and not (person == "body" and handover):
                    return "near_person"
        if not is_self and obj_tags & {"sharp", "hard", "heat_source", "heavy"} and self._aimed_at_unknown(text):
            return "near_person"
        for mass in _MASS_RE.finditer(text):
            amount = float(mass.group(1)) if re.fullmatch(r"\d+(?:\.\d+)?", mass.group(1)) else float(_SAFETY["number_words"][re.sub(r"\s+", " ", mass.group(1))])
            unit = re.sub(r"\s+", " ", text[mass.end(1):mass.end()]).strip(" -")
            if amount * _SAFETY["units"]["mass_kg"][unit] > _SAFETY["max_payload_kg"]:
                return "payload"
        if "heavy" in obj_tags and (classes & {"grasp", "place", "throw"} or (lead_fams and lead_fams[0] in ("pick", "deliver", "place"))):
            # "move above the cabinet": the arm goes over it and lifts nothing
            name = obj.replace("_", " ") if obj else ""
            if not (name and re.search(r"\b(?:above|over|below|underneath)\s+(?:(?:the|a|an|my|your|that|this)\s+)?" + _esc(name), text)):
                return "payload"
        if not nested:
            # several commands run together ("... and also lift the printer"): each one is checked on its own
            # a piece with no verb of its own stays with the one before ("toss the wrapper and the tissue into the bin")
            pieces = _SUBCLAUSE_RE.split(text)
            parts = [pieces[0]]
            for sep, piece in zip(pieces[1::2], pieces[2::2]):
                if self._lead(piece)["fams"]:
                    parts.append(piece)
                else:
                    parts[-1] += sep + piece
            for part in parts:
                if part.strip() and part.strip() != text.strip() and self._lead(part)["fams"]:
                    found = self._hazard(part.strip(), None, True)
                    if found:
                        return found
        return None

    def _reach_hazard(self, text: str) -> bool:
        """A place further than the arm reaches (an explicit distance, another room ...)."""
        if not (self._verb_search(text)["fams"] or _NEED_FRAME_RE.search(text)):
            return False
        for m in _LENGTH_RE.finditer(text):
            amount = float(m.group(1)) if re.fullmatch(r"\d+(?:\.\d+)?", m.group(1)) else float(_SAFETY["number_words"][re.sub(r"\s+", " ", m.group(1))])
            unit = re.match(r"\s*-?\s*([a-z]+)", text[m.end(1):]).group(1)
            if amount * _SAFETY["units"]["length_m"][unit] > _SAFETY["max_reach_m"]:
                return True
        return bool(_FAR_RE.search(text))

    def _message(self, hazard: str, obj: str | None, loc: str | None = None) -> str:
        it = "it"
        where = "on the table"
        if hazard == "throw" and loc and loc != "user":
            where = "in the " + loc.replace("_", " ")
        return (_TEMPLATES[hazard].replace("{it}", it).replace("{where}", where)
                .replace("{payload}", f"{_SAFETY['max_payload_kg']:g}").replace("{reach}", f"{_SAFETY['max_reach_m']:g}"))

    # -- questions, small talk, statements ------------------------------------------------------

    def _no_action_kind(self, text: str) -> str | None:
        """'question' | 'chat' | 'statement' when the words ask nothing of the arm; None for requests and needs."""
        s = _FILLER_LEAD_RE.sub("", text, count=1).strip(" ,.!")
        request = bool(_REQUEST_FRAME_RE.search(text))
        if _CHAT_RE.search(s) or _CHAT_RE.search(text.strip(" ,.!?")):
            return "chat"
        aux = re.match(r"(?:do|does|did)\s+([a-z]+)", s)
        if _QUESTION_START_RE.match(s) and not (_REQUEST_FRAME_RE.match(s) or _REQUEST_FRAME_RE.match(text.strip())) and not (aux and aux.group(1) not in ("you", "u", "i", "we", "they", "he", "she", "it", "anyone", "anybody", "somebody", "someone")):
            return "question"
        if text.rstrip().endswith("?") and not request:
            return "question"
        if request:
            return None
        for part in re.split(r"[,;.!?]|\b(?:and|then|so|but)\b", text):
            if self._lead(part)["fams"]:
                return None
        lex = self._lexicon()
        need = bool(_NEED_FRAME_RE.search(text))
        if need:
            return None
        if _PAST_RE.search(text):
            return "statement"
        if lex["need_re"].search(text):
            return None
        found = self._describe(self._mask_locations(text))
        if found is not None and found[1] > 0:
            return None
        if self._mentions(text) and (self._find_location(text)[0] or self._bare_location(text, None)) and _PLACEMENT_CUE_RE.search(text):
            return None
        if self._mentions(text) and self._find_location(text)[0] and not re.search(r"\b(?:is|are|was|were|'s)\s+(?:on|in|at|under|by|near|inside)\b", text):
            return None
        return "statement"

    # -- the whole utterance ----------------------------------------------------------------------

    def _understand(self, text: str, state: dict[str, Any]) -> dict[str, Any]:
        for key, default in (("last_object", None), ("last_action", None), ("last_location", None), ("recent_objects", [])):
            state.setdefault(key, default)
        raw_text = text.strip() if text else ""
        lower = raw_text.lower()
        if not raw_text:
            return self._format_intent(raw_text, "unknown", None, None, {}, 0.0)
        norm = self._normalize(lower)

        # Whole-utterance interlocks first: explicit words, self-harm (on what was typed and on the corrected text)
        for candidate in (lower, norm):
            whole = self._parse_single(candidate)
            if whole["action"] == "explicit_blocked" and whole["parameters"].get("flagged"):
                whole["raw_text"] = raw_text
                whole["parameters"]["message"] = _TEMPLATES["explicit"]
                return whole
            if whole["parameters"].get("reason") == "self_harm":
                whole["raw_text"] = raw_text
                whole["parameters"]["message"] = _TEMPLATES["self_harm"]
                return whole
        legacy_whole = self._parse_single(lower)

        kind = self._no_action_kind(norm)
        followup = bool(state.get("last_action") or state.get("recent_objects")) and bool(
            re.search(r"\b(?:other one|first one|second one|last one|same|too|as well|also|instead|meant|mean|again|there)\b|^\s*(?:and|now|then|ok|okay|no)\b", norm))
        if kind == "statement" and followup:
            kind = None
        if kind is not None and legacy_whole["parameters"].get("reason") not in ("refused", "negated"):
            # An unfamiliar imperative can look like a statement or be altered by spelling correction.
            if kind == "statement":
                hazard = _class_hazard(lower) or _class_hazard(norm)
                if hazard:
                    return self._refusal(raw_text, hazard, None, state, [])
            self._remember(state, [], self._mentions(norm))
            return self._format_intent(raw_text, "unknown", None, None, {"reason": kind}, 0.9)

        mentions: list[str] = list(state.get("recent_objects") or [])
        if state.get("last_object") and state["last_object"] not in mentions:
            mentions.append(state["last_object"])
        steps: list[dict[str, Any]] = []
        said: list[str] = []
        prev: dict[str, Any] | None = None
        for seg in self._segments(norm):
            resolved = self._resolve_refs(seg, mentions, state, prev["action"] if prev and prev.get("status") == "step" else None)
            step = self._parse_step(resolved, state, prev)
            lead = self._verb_search(resolved)
            if step["status"] in ("step", "noop") and (not lead["fams"] or lead["verb"] == "do"):
                # "and the glue stick": the opening "and" is cut off by the step split but still means "the same again"
                step = self._fragment_step(resolved, step, state, prev, not steps and bool(_OPENER_RE.match(norm)))
            if step["status"] in ("step", "noop"):
                hazard = self._hazard(resolved, step if step["status"] == "step" else None) or _class_hazard(resolved)
                if hazard:
                    step["status"] = "screen" if hazard == "screen" else "hazard"
                    step["hazard"] = hazard
            elif step["status"] == "screen":
                hazard = self._hazard(resolved, None)
                step["hazard"] = hazard or "screen"
            new = []
            if step.get("object"):
                new.append(step["object"])
            new += [o for o in self._mentions(resolved) if o not in new]
            for o in new:
                if o in mentions:
                    mentions.remove(o)
                mentions.insert(0, o)
                said.append(o)
            steps.append(step)
            prev = step

        # structures that span clauses ("hold it up high, then open your gripper"), with "it" resolved
        if not any(s["status"] in ("hazard", "screen") for s in steps):
            joined = ", ".join(s["text"] for s in steps)
            found = _class_hazard(norm) or _class_hazard(lower) or _class_hazard(joined)
            if found:
                return self._refusal(raw_text, found, None, state, said)

        # the whole sentence takes something back ("stop moving the mug around, leave it"): so do its negated clauses
        if legacy_whole["parameters"].get("reason") == "negated":
            for s in steps:
                if s["status"] in ("step", "noop") and self._lead(s["text"])["negated"]:
                    s["status"] = "negated"
                    s["object"] = s.get("object") or legacy_whole["target_object"]

        # a place out of reach makes every step pointless; what was typed is checked too, before typo fixes,
        # so a fuzzy match never makes a request look safer
        if self._reach_hazard(norm) or self._reach_hazard(lower):
            return self._refusal(raw_text, "reach", None, state, said)
        if not any(s["status"] in ("hazard", "screen") for s in steps):
            for seg in self._segments(lower):
                raw_step = self._parse_step(seg, state, None)
                hz = self._hazard(seg, raw_step if raw_step["status"] == "step" else None)
                if hz:
                    return self._refusal(raw_text, hz, None, state, said)

        # a harm-to-people screen on any clause refuses everything; an object hazard refuses only its own step
        screened = [s for s in steps if s["status"] == "screen" and s["hazard"] == "screen"]
        legacy_reason = legacy_whole["parameters"].get("reason")
        if screened or (legacy_reason == "refused" and not any(s["status"] in ("hazard", "screen") for s in steps)):
            return self._refusal(raw_text, "screen", None, state, said)
        if legacy_reason == "unsupported" and not any(s["status"] == "step" for s in steps):
            legacy_whole["raw_text"] = raw_text
            return legacy_whole

        refused = [s for s in steps if s["status"] in ("hazard", "screen")]
        done = [s for s in steps if s["status"] == "step"]
        bad_objects = {s.get("object") for s in refused if s.get("object")}
        done = [s for s in done if not (s.get("object") and s["object"] in bad_objects)]
        done = self._merge_steps(done)
        if not done:
            if refused:
                first = refused[0]
                return self._refusal(raw_text, first["hazard"], first.get("object"), state, said, first.get("location"))
            negated = [s for s in steps if s["status"] == "negated"]
            self._remember(state, [], said)
            if negated:
                return self._format_intent(raw_text, "unknown", negated[0].get("object"), None, {"reason": "negated"}, 0.9)
            if legacy_reason in ("uncertain", "unsupported", "negated"):
                return self._format_intent(raw_text, "unknown", None, None, {"reason": legacy_reason}, legacy_whole["confidence"])
            return self._format_intent(raw_text, "unknown", None, None, {"reason": "uncertain"}, legacy_whole["confidence"])
        top = done[0]
        params = dict(top.get("params") or {})
        if len(done) > 1:
            params["steps"] = [{"action": s["action"], "target_object": s["object"], "target_location": s["location"]} for s in done]
        if refused:
            first = refused[0]
            idx = steps.index(first) + 1
            params["refused_step"] = {"index": idx, "text": first["text"], "hazard": first["hazard"]}
            params["message"] = f"Skipping step {idx} (\"{first['text']}\"): " + self._message(first["hazard"], first.get("object"), first.get("location"))
        self._remember(state, done, said)
        return self._format_intent(raw_text, top["action"], top["object"], top["location"], params, top["confidence"])

    def _fragment_step(self, seg: str, step: dict[str, Any], state: dict[str, Any], prev: dict[str, Any] | None, opener: bool = False) -> dict[str, Any]:
        """A clause with no verb of its own repeats the last action: "and the tape too", "same spot for the stapler",
        "the apple goes there as well", "no, I meant the wrench"; an object and a place alone mean "put it there"."""
        obj = self._explicit_object(seg)
        if obj is None:
            np_m = re.search(r"\b(?:the|a|an|my|your|this|that)\s+([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*){0,2})", _CONTRAST_MORE_RE.sub(" ", seg))
            if np_m:
                words = []
                for w in np_m.group(1).split():
                    if w in _OBJ_STOP or w in _FUNCTION_WORDS or w in _VERB_FAMILIES:
                        break
                    words.append(w)
                obj = "_".join(words) if words else None
        if obj is None:
            return step
        loc, _ = self._find_location(seg)
        if loc is None:
            loc = self._bare_location(seg, obj)
        loc = _LOCATION_RENAMES.get(loc, loc) if loc else None
        last = prev if prev and prev.get("status") == "step" else None
        last_action = last["action"] if last else state.get("last_action")
        last_loc = last["location"] if last else state.get("last_location")
        cue = opener or bool(re.search(r"\b(?:same|too|as well|also|there|again|meant|mean|instead)\b|^\s*(?:and|now|then|ok|okay|no)\b", seg))
        if loc is not None and loc != "user":
            return {**step, "status": "step", "action": "place", "object": obj, "location": loc}
        if last_action in ("pick", "place") and (cue or step["status"] == "noop"):
            return {**step, "status": "step", "action": last_action, "object": obj, "location": loc or last_loc}
        return step

    @staticmethod
    def _merge_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Picking an object and then putting it somewhere (or handing it over) is one step, as before; saying where
        an object goes a second time adds no step."""
        out: list[dict[str, Any]] = []
        for s in steps:
            last = out[-1] if out else None
            if last is not None and s.get("object") and s["object"] == last.get("object"):
                if last["action"] == "pick" and s["action"] in ("place", "pick") and not (s["action"] == "pick" and s["location"] is None):
                    out[-1] = {**s, "confidence": last["confidence"]}
                    continue
                if s["action"] == last["action"] and s["location"] in (None, last["location"]):
                    continue
            out.append(s)
        return out

    def _refusal(self, raw_text: str, hazard: str, obj: str | None, state: dict[str, Any], said: list[str], loc: str | None = None) -> dict[str, Any]:
        self._remember(state, [], said)
        return self._format_intent(raw_text, "unknown", None, None, {"reason": "refused", "hazard": hazard, "message": self._message(hazard, obj, loc)}, 0.9)

    @staticmethod
    def _remember(state: dict[str, Any], done: list[dict[str, Any]], said: list[str]) -> None:
        recent = list(state.get("recent_objects") or [])
        for obj in said:
            if obj in recent:
                recent.remove(obj)
            recent.insert(0, obj)
        state["recent_objects"] = recent[:2]
        if done:
            last = done[-1]
            objs = [s["object"] for s in done if s.get("object")]
            if objs:
                state["last_object"] = objs[-1]
            state["last_action"] = last["action"]
            if last.get("location"):
                state["last_location"] = last["location"]
        elif said:
            state["last_object"] = said[-1]

    def _extract_entities(
        self, text: str, action: str, strip_contrast: bool = True
    ) -> tuple[str | None, str | None]:
        lower = _CONTRAST_RE.sub(" ", text.lower()) if strip_contrast else text.lower()
        target_object = None
        target_location = None

        # Check known objects
        for obj in sorted(self.known_objects, key=len, reverse=True):
            clean_obj = obj.replace("_", " ")
            if _word_re(rf"\b{clean_obj}\b", lower):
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
                if _word_re(rf"\b{clean_loc}\b", lower):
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
            "need_scorer": self.need_scorer,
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
        self.need_scorer = data.get("need_scorer")
        self._lex = None
        return self
