ACTIVITY_FACTORS = {
    "sedentary": 1.2,      # 久坐少動
    "light": 1.375,        # 輕度活動
    "moderate": 1.55,      # 中度活動
    "active": 1.725,       # 高度活動
}


def calculate_bmr(gender: str, weight_kg: float, height_cm: float, age: int) -> float:
    # Mifflin-St Jeor 公式
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return round(base + 5 if gender == "male" else base - 161, 1)


def calculate_tdee(bmr: float, activity_level: str) -> float:
    factor = ACTIVITY_FACTORS.get(activity_level, 1.2)
    return round(bmr * factor, 1)


def calculate_net_carbs(total_carbs_g: float, fiber_g: float) -> float:
    return round(max(0.0, total_carbs_g - fiber_g), 1)


def calculate_calories_from_macros(protein_g: float, carbs_g: float, fat_g: float) -> float:
    return round(protein_g * 4 + carbs_g * 4 + fat_g * 9, 1)