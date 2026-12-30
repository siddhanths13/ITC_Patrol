from app.config import Settings


def test_gmail_environment_aliases_are_loaded_from_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "GCG_GOOGLE_CLIENT_ID=fake-client-id",
                "GCG_GOOGLE_CLIENT_SECRET=fake-client-secret",
                "GCG_GOOGLE_REDIRECT_URI=http://localhost:3000/api/gmail/callback",
                "GCG_TOKEN_ENCRYPTION_KEY=fake-encryption-key",
                "GCG_FRONTEND_URL=http://localhost:3000",
                "GCG_COOKIE_SECURE=false",
            ]
        ),
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.gmail_client_id == "fake-client-id"
    assert settings.gmail_client_secret == "fake-client-secret"
    assert settings.gmail_redirect_uri == "http://localhost:3000/api/gmail/callback"
    assert settings.gmail_token_encryption_key == "fake-encryption-key"
    assert settings.public_base_url == "http://localhost:3000"
    assert settings.google_client_id == settings.gmail_client_id
    assert settings.google_client_secret == settings.gmail_client_secret
    assert settings.google_redirect_uri == settings.gmail_redirect_uri
    assert settings.token_encryption_key == settings.gmail_token_encryption_key
    assert settings.frontend_url == settings.public_base_url
    assert settings.cookie_secure is False


def test_previous_gmail_prefixed_environment_names_remain_supported(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "GCG_GMAIL_CLIENT_ID=fake-client-id",
                "GCG_GMAIL_CLIENT_SECRET=fake-client-secret",
                "GCG_GMAIL_REDIRECT_URI=http://localhost:3000/api/gmail/callback",
                "GCG_GMAIL_TOKEN_ENCRYPTION_KEY=fake-encryption-key",
                "GCG_PUBLIC_BASE_URL=http://localhost:3000",
            ]
        ),
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.gmail_client_id == "fake-client-id"
    assert settings.gmail_client_secret == "fake-client-secret"
    assert settings.gmail_redirect_uri == "http://localhost:3000/api/gmail/callback"
    assert settings.gmail_token_encryption_key == "fake-encryption-key"
    assert settings.public_base_url == "http://localhost:3000"
