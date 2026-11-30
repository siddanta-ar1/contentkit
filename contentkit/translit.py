"""Devanagari -> Hinglish (the Roman spelling Hindi viewers actually type: "kya", "bhai", "nahi").

Whisper writes Hindi speech in Devanagari. Most Hindi streamer clips caption in Roman
Hinglish because it reads faster on a phone and reaches Hindi speakers who don't read
Devanagari. Academic schemes (ITRANS, IAST) give "kyA" / "kyā"; this gives "kya".

Rules: a dictionary for the commonest words, then letter mapping with Hindi schwa deletion
(the inherent "a" is dropped word-finally and in a V C _ C V position: karana -> karna).
"""
import re

COMMON = {
    "हम": "hum", "तुम": "tum", "है": "hai", "हैं": "hain", "नहीं": "nahi", "नही": "nahi", "में": "mein",
    "मैं": "main", "क्या": "kya", "यह": "yeh", "ये": "ye", "वह": "woh", "वो": "wo", "और": "aur", "भी": "bhi",
    "तो": "toh", "कुछ": "kuch", "बहुत": "bahut", "अच्छा": "accha", "ठीक": "theek", "भाई": "bhai", "यार": "yaar",
    "क्यों": "kyun", "कैसे": "kaise", "कैसा": "kaisa", "एक": "ek", "मुझे": "mujhe", "तुझे": "tujhe", "आप": "aap",
    "हाँ": "haan", "हां": "haan", "पर": "par", "लेकिन": "lekin", "अब": "ab", "सब": "sab", "कोई": "koi",
    "मेरा": "mera", "मेरी": "meri", "मेरे": "mere", "तेरा": "tera", "तेरी": "teri", "उसको": "usko", "इसको": "isko",
    "गया": "gaya", "गई": "gayi", "गए": "gaye", "किया": "kiya", "दिया": "diya", "लिया": "liya", "रहा": "raha",
    "रही": "rahi", "रहे": "rahe", "था": "tha", "थी": "thi", "थे": "the", "सच": "sach", "पागल": "pagal",
    "देखो": "dekho", "चलो": "chalo", "बोलो": "bolo", "अरे": "arre", "ओए": "oye", "बस": "bas", "मत": "mat",
}

CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h", "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "d", "ढ़": "rh", "फ़": "f",
    "य़": "y",
}
NUKTA = {"क": "k", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "rh", "फ": "f", "य": "y"}
VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o",
          "औ": "au", "ऋ": "ri", "ऑ": "o", "ॲ": "e"}
# matra -> (medial, word-final)
MATRAS = {"ा": ("aa", "a"), "ि": ("i", "i"), "ी": ("ee", "i"), "ु": ("u", "u"), "ू": ("oo", "u"),
          "े": ("e", "e"), "ै": ("ai", "ai"), "ो": ("o", "o"), "ौ": ("au", "au"), "ृ": ("ri", "ri"),
          "ॅ": ("e", "e"), "ॉ": ("o", "o")}
NASAL = {"ं": "n", "ँ": "n", "ः": "h"}
VIRAMA, NUKTA_SIGN = "्", "़"
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def _word(word):
    if word in COMMON:
        return COMMON[word]
    # units: [roman consonant or "", vowel text or None (inherent a), is_independent_vowel]
    units, i = [], 0
    while i < len(word):
        ch = word[i]
        if ch in CONS:
            cons = CONS[ch]
            if i + 1 < len(word) and word[i + 1] == NUKTA_SIGN:
                cons = NUKTA.get(ch, cons)
                i += 1
            units.append([cons, None, False])
        elif ch in VOWELS:
            units.append(["", VOWELS[ch], True])
        elif ch in MATRAS and units:
            final = i == len(word) - 1 or (i == len(word) - 2 and word[-1] in NASAL)
            units[-1][1] = MATRAS[ch][1 if final else 0]
        elif ch == VIRAMA and units:
            units[-1][1] = ""
        elif ch in NASAL and units:
            if units[-1][1] is None:
                units[-1][1] = "a"
            units[-1][1] += NASAL[ch]
        elif ch == NUKTA_SIGN:
            pass
        else:
            units.append([ch, "", False])
        i += 1
    cons_units = [u for u in units if u[0] and not u[2]]
    # schwa deletion: word-final, then medial V C(a) C V right to left
    if len(units) > 1 and units[-1][1] is None and units[-1][0]:
        units[-1][1] = ""
    j = len(units) - 2
    while j >= 1:
        u, prev, nxt = units[j], units[j - 1], units[j + 1]
        if (u[1] is None and u[0] and prev[1] not in ("",) and nxt[0] and nxt[1] not in ("", None)
                or u[1] is None and u[0] and prev[1] not in ("",) and nxt[0] and nxt[1] is None and j + 1 < len(units) - 1):
            u[1] = ""
            j -= 2
            continue
        j -= 1
    del cons_units
    return "".join(c + ("a" if v is None else v) for c, v, _ in units)


def to_hinglish(text):
    """Romanize the Devanagari words in a string; Latin words, numbers and emoji pass through."""
    if not DEVANAGARI.search(text):
        return text
    text = text.translate(DIGITS).replace("।", ".").replace("॥", ".")
    return re.sub(r"[ऀ-ॿ]+", lambda m: _word(m.group(0)), text)


def has_devanagari(text):
    return bool(DEVANAGARI.search(text or ""))
