from django.db import connection
from contextlib import closing
from .models import Product


def dictfetchall(cursor):
    columns = [col[0] for col in cursor.description]
    return [
        dict(zip(columns, row)) for row in cursor.fetchall()
    ]


def dictfetchone(cursor):
    row = cursor.fetchone()
    if row is None:
        return False
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def get_categories():
    with closing(connection.cursor()) as cursor:
        cursor.execute("""SELECT * FROM category""")
        categories = dictfetchall(cursor)
        return categories


def get_products():
    return Product.objects.select_related('category').all()

def get_users():
    with closing(connection.cursor()) as cursor:
        cursor.execute("""SELECT * FROM user""")
        users = dictfetchall(cursor)
        return users

def get_suggestions():
    with closing(connection.cursor()) as cursor:
        cursor.execute("""SELECT * FROM suggestion""")
        suggestions = dictfetchall(cursor)
        return suggestions