"""Tabla de vacaciones del artículo 76 de la Ley Federal del Trabajo (reforma vigente desde 2023)."""


def lft_vacation_days(years):
    """Días de vacaciones al cumplir ``years`` años de servicio (0 antes del primer año).

    1 año: 12, 2: 14, 3: 16, 4: 18, 5: 20; desde el sexto año suben 2 días por cada 5 años:
    6 a 10: 22, 11 a 15: 24, 16 a 20: 26...
    """
    if years < 1:
        return 0
    if years <= 5:
        return 10 + 2 * years
    return 22 + 2 * ((years - 6) // 5)
