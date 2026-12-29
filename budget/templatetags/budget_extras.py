from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def euros(valeur):
    """12345.6 -> « 12 346 € » (espaces insécables)."""
    if valeur in (None, ""):
        return "–"
    try:
        n = int(round(Decimal(valeur)))
    except (InvalidOperation, TypeError, ValueError):
        return valeur
    return f"{n:,}".replace(",", "\u202f") + "\u00a0€"


@register.filter
def pct(valeur):
    if valeur is None:
        return ""
    v = float(valeur)
    signe = "+" if v > 0 else ""
    return f"{signe}{v:.0f}\u00a0%"


@register.filter
def nombre(valeur):
    """Valeur brute pour un champ de saisie (sans décimales inutiles)."""
    if valeur is None:
        return ""
    v = Decimal(valeur)
    return str(int(v)) if v == v.to_integral_value() else str(v)


@register.filter
def get(dico, cle):
    return dico.get(cle) if dico else None
