-- The auth_* tables of a SQLite database built by the first revision that
-- generated apps ship (appkit_user 0.10.0).

CREATE TABLE auth_users (
    id INTEGER NOT NULL,
    email VARCHAR(200) NOT NULL,
    name VARCHAR(200),
    avatar_url VARCHAR(500),
    _password VARCHAR(200),
    is_verified BOOLEAN NOT NULL,
    is_admin BOOLEAN NOT NULL,
    is_active BOOLEAN NOT NULL,
    needs_password_reset BOOLEAN NOT NULL,
    roles VARCHAR DEFAULT '[]' NOT NULL,
    last_login DATETIME DEFAULT CURRENT_TIMESTAMP,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (email)
);

CREATE INDEX ix_auth_users_id ON auth_users (id);

CREATE TABLE auth_oauth_accounts (
    id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    account_id VARCHAR(100) NOT NULL,
    account_email VARCHAR(200) NOT NULL,
    access_token VARCHAR NOT NULL,
    refresh_token VARCHAR,
    expires_at DATETIME,
    token_type VARCHAR(20) NOT NULL,
    scope VARCHAR(500),
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE CASCADE,
    CONSTRAINT uq_oauth_provider_account UNIQUE (provider, account_id)
);

CREATE INDEX ix_oauth_accounts_user_id ON auth_oauth_accounts (user_id);

CREATE TABLE auth_oauth_states (
    id INTEGER NOT NULL,
    user_id INTEGER,
    session_id VARCHAR(200) NOT NULL,
    state VARCHAR(200) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    code_verifier VARCHAR(200),
    expires_at DATETIME NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE SET NULL
);

CREATE INDEX ix_oauth_states_expires_at ON auth_oauth_states (expires_at);

CREATE TABLE auth_sessions (
    id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    session_id VARCHAR(200) NOT NULL,
    expires_at DATETIME NOT NULL,
    created DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE CASCADE,
    UNIQUE (session_id)
);
