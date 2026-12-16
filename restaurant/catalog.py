"""Small, editable dish taxonomy shared by migration, forms, seed and public menu."""
CATEGORIES = ('Закуски','Салаты','Супы','Горячие блюда','Гарниры','Десерты','Напитки','Другое')


def infer_category(name):
    name=name.casefold()
    for category,words in (
        ('Салаты',('салат','цезарь','оливье')),
        ('Закуски',('брускет','закуск','тартар','карпаччо','паштет')),
        ('Супы',('суп','борщ','солянк','бульон')),
        ('Напитки',('чай','кофе','лимонад','сок','морс','вода','вино','коктейль')),
        ('Десерты',('медовик','фондан','десерт','торт','морожен','чизкейк','тирамису')),
        ('Гарниры',('картофель','овощи на гриле','гарнир')),
        ('Горячие блюда',('паста','ризотто','лосось','стейк','цыплёнок','цыпленок','котлет','пицц'))):
        if any(word in name for word in words):
            return category
    return 'Другое'


def group_dishes(rows):
    return [(category,[row for row in rows if row['category']==category]) for category in CATEGORIES
            if any(row['category']==category for row in rows)]
