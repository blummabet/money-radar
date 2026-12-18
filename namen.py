"""18.12. (Lucas: Kasimpasa – Fenerbahce „Spiel nicht auf Polymarket", war aber dort): NFKD + ASCII ließ Buchstaben
ohne Zerlegung einfach fallen — türkisches „ı" verschwand (Kasımpaşa → „kasmpasa"), dazu ø, æ, ß, ł, đ.
Eine Stelle für alle Namensvergleiche. REIN."""
import unicodedata

_ERSATZ = str.maketrans({"ı": "i", "İ": "I", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
                         "ß": "ss", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ð": "d", "Ð": "D", "þ": "th",
                         "Þ": "Th", "ħ": "h", "Ħ": "H", "ŋ": "n"})


def ascii_flach(s, form="NFKD") -> str:
    """Akzente weg, Sonderbuchstaben umschreiben, Rest ASCII. Groß/klein bleibt wie es ist."""
    return unicodedata.normalize(form, str(s or "").translate(_ERSATZ)).encode("ascii", "ignore").decode()
