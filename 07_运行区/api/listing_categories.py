"""Category names shared by drawing registration and the WorkBuddy listing bridge."""

CATEGORIES = {
    "休闲裤": ("休闲裤", "工装裤", "运动裤", "西裤", "长裤", "裤子"),
    "牛仔裤": ("牛仔裤", "牛仔"),
    "卫衣": ("卫衣", "绒衫", "帽衫"),
    "针织衫/毛衣": ("针织衫", "毛衣", "开衫", "羊毛衫", "羊绒衫", "羊毛"),
    "衬衫": ("衬衫", "衬衣"),
    "夹克": ("夹克", "夹克外套"),
    "棉衣": ("棉衣", "棉服", "棉袄"),
    "羽绒服": ("羽绒服", "羽绒衣"),
    "T恤": ("t恤",),
    "POLO衫": ("polo衫", "polo"),
}
ALIASES = sorted(((alias, category) for category, aliases in CATEGORIES.items() for alias in aliases),
                 key=lambda entry: -len(entry[0]))


def validate_category(value, *, required=False):
    name = str(value or "").strip()
    if name not in CATEGORIES and (name or required):
        raise ValueError("请选择支持的上架类目")
    return name


def requirement_category(requirement):
    explicit = str(requirement.get("category") or "").strip()
    if explicit:
        return explicit
    name = "".join(str(requirement.get("product_name") or "").split()).casefold()
    return next((category for alias, category in ALIASES if alias.casefold() in name), "")
