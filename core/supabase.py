# core/supabase.py

from supabase import Client, ClientOptions, create_client

from config.settings import settings


def get_supabase() -> Client:
    # A fresh public Auth client for each signup/login. Never sign users into
    # the shared privileged database client or retain a user's session here.
    return create_client(
        settings.SUPABASE_URL,
        settings.SUPABASE_PUBLISHABLE_KEY,
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
        ),
    )
