from app.config import Settings


def test_hosted_database_urls_get_the_psycopg_driver():
    url = "postgresql://user:pw@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert Settings(database_url=url).database_url == (
        "postgresql+psycopg://user:pw@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require")
    assert Settings(database_url="postgres://u:p@host/db").database_url == "postgresql+psycopg://u:p@host/db"


def test_a_url_that_already_names_its_driver_is_kept():
    url = "postgresql+psycopg://finder:finder@localhost:5432/finder"
    assert Settings(database_url=url).database_url == url
    assert Settings(database_url="sqlite://").database_url == "sqlite://"
