-- The auth_* tables of a PostgreSQL database built by the revisions of appkit
-- (9beec6124919 to be2a7266fe6a), dumped with pg_dump --schema-only.

CREATE TABLE public.auth_login_throttle (
    key character varying(64) NOT NULL,
    failures integer DEFAULT 0 NOT NULL,
    window_started_at timestamp with time zone NOT NULL,
    locked_until timestamp with time zone
);

CREATE TABLE public.auth_oauth_accounts (
    id integer NOT NULL,
    user_id integer NOT NULL,
    provider character varying(50) NOT NULL,
    account_id character varying(100) NOT NULL,
    account_email character varying(200) NOT NULL,
    access_token character varying NOT NULL,
    refresh_token character varying,
    expires_at timestamp without time zone,
    token_type character varying(20),
    scope character varying(500),
    created timestamp with time zone DEFAULT now() NOT NULL,
    updated timestamp with time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE public.auth_oauth_accounts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_oauth_accounts_id_seq OWNED BY public.auth_oauth_accounts.id;

CREATE TABLE public.auth_oauth_states (
    id integer NOT NULL,
    user_id integer,
    session_id character varying(200) NOT NULL,
    state character varying(200) NOT NULL,
    provider character varying(50) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created timestamp with time zone DEFAULT now() NOT NULL,
    updated timestamp with time zone DEFAULT now() NOT NULL,
    code_verifier character varying(200)
);

CREATE SEQUENCE public.auth_oauth_states_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_oauth_states_id_seq OWNED BY public.auth_oauth_states.id;

CREATE TABLE public.auth_password_history (
    id integer NOT NULL,
    user_id integer NOT NULL,
    password_hash character varying(200) NOT NULL,
    changed_at timestamp without time zone DEFAULT now() NOT NULL,
    change_reason character varying(50),
    created timestamp without time zone DEFAULT now() NOT NULL,
    updated timestamp without time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE public.auth_password_history_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_password_history_id_seq OWNED BY public.auth_password_history.id;

CREATE TABLE public.auth_password_reset_requests (
    id integer NOT NULL,
    email character varying(200) NOT NULL,
    ip_address character varying(45),
    created timestamp without time zone DEFAULT now() NOT NULL,
    updated timestamp without time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE public.auth_password_reset_requests_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_password_reset_requests_id_seq OWNED BY public.auth_password_reset_requests.id;

CREATE TABLE public.auth_password_reset_tokens (
    id integer NOT NULL,
    user_id integer NOT NULL,
    token character varying(64) NOT NULL,
    email character varying(200),
    reset_type character varying(50) NOT NULL,
    is_used boolean DEFAULT false NOT NULL,
    expires_at timestamp without time zone NOT NULL,
    created timestamp without time zone DEFAULT now() NOT NULL,
    updated timestamp without time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE public.auth_password_reset_tokens_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_password_reset_tokens_id_seq OWNED BY public.auth_password_reset_tokens.id;

CREATE TABLE public.auth_sessions (
    id integer NOT NULL,
    user_id integer NOT NULL,
    session_id character varying(200) NOT NULL,
    expires_at timestamp without time zone NOT NULL,
    created timestamp without time zone DEFAULT now(),
    updated timestamp without time zone DEFAULT now()
);

CREATE SEQUENCE public.auth_sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_sessions_id_seq OWNED BY public.auth_sessions.id;

CREATE TABLE public.auth_users (
    id integer NOT NULL,
    email character varying(200) NOT NULL,
    name character varying(200),
    avatar_url character varying(1500),
    _password character varying(200),
    is_verified boolean,
    is_admin boolean,
    is_active boolean,
    last_login timestamp with time zone DEFAULT now(),
    needs_password_reset boolean,
    roles character varying[] DEFAULT '{}'::character varying[] NOT NULL,
    created timestamp with time zone DEFAULT now() NOT NULL,
    updated timestamp with time zone DEFAULT now() NOT NULL
);

CREATE SEQUENCE public.auth_users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

ALTER SEQUENCE public.auth_users_id_seq OWNED BY public.auth_users.id;

ALTER TABLE ONLY public.auth_oauth_accounts ALTER COLUMN id SET DEFAULT nextval('public.auth_oauth_accounts_id_seq'::regclass);

ALTER TABLE ONLY public.auth_oauth_states ALTER COLUMN id SET DEFAULT nextval('public.auth_oauth_states_id_seq'::regclass);

ALTER TABLE ONLY public.auth_password_history ALTER COLUMN id SET DEFAULT nextval('public.auth_password_history_id_seq'::regclass);

ALTER TABLE ONLY public.auth_password_reset_requests ALTER COLUMN id SET DEFAULT nextval('public.auth_password_reset_requests_id_seq'::regclass);

ALTER TABLE ONLY public.auth_password_reset_tokens ALTER COLUMN id SET DEFAULT nextval('public.auth_password_reset_tokens_id_seq'::regclass);

ALTER TABLE ONLY public.auth_sessions ALTER COLUMN id SET DEFAULT nextval('public.auth_sessions_id_seq'::regclass);

ALTER TABLE ONLY public.auth_users ALTER COLUMN id SET DEFAULT nextval('public.auth_users_id_seq'::regclass);

ALTER TABLE ONLY public.auth_oauth_accounts
    ADD CONSTRAINT auth_oauth_accounts_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_oauth_states
    ADD CONSTRAINT auth_oauth_states_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_users
    ADD CONSTRAINT auth_users_email_key UNIQUE (email);

ALTER TABLE ONLY public.auth_users
    ADD CONSTRAINT auth_users_pkey PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_login_throttle
    ADD CONSTRAINT pk_auth_login_throttle PRIMARY KEY (key);

ALTER TABLE ONLY public.auth_password_history
    ADD CONSTRAINT pk_password_history PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_password_reset_requests
    ADD CONSTRAINT pk_password_reset_requests PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_password_reset_tokens
    ADD CONSTRAINT pk_password_reset_tokens PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_sessions
    ADD CONSTRAINT pk_user_sessions PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_oauth_accounts
    ADD CONSTRAINT uq_oauth_provider_account UNIQUE (provider, account_id);

ALTER TABLE ONLY public.auth_password_history
    ADD CONSTRAINT uq_password_history_user_hash UNIQUE (user_id, password_hash);

ALTER TABLE ONLY public.auth_password_reset_tokens
    ADD CONSTRAINT uq_password_reset_tokens_token UNIQUE (token);

ALTER TABLE ONLY public.auth_sessions
    ADD CONSTRAINT uq_user_sessions_session_id UNIQUE (session_id);

CREATE INDEX idx_login_throttle_window_started ON public.auth_login_throttle USING btree (window_started_at);

CREATE INDEX idx_password_history_user_id_changed ON public.auth_password_history USING btree (user_id, changed_at);

CREATE INDEX idx_password_reset_requests_created ON public.auth_password_reset_requests USING btree (created);

CREATE INDEX idx_password_reset_requests_email_created ON public.auth_password_reset_requests USING btree (email, created);

CREATE INDEX idx_password_reset_tokens_token_expires ON public.auth_password_reset_tokens USING btree (token, expires_at);

CREATE INDEX idx_password_reset_tokens_user_id_used ON public.auth_password_reset_tokens USING btree (user_id, is_used);

CREATE INDEX ix_oauth_accounts_user_id ON public.auth_oauth_accounts USING btree (user_id);

CREATE INDEX ix_oauth_states_expires_at ON public.auth_oauth_states USING btree (expires_at);

ALTER TABLE ONLY public.auth_oauth_accounts
    ADD CONSTRAINT auth_oauth_accounts_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.auth_users(id);

ALTER TABLE ONLY public.auth_oauth_states
    ADD CONSTRAINT auth_oauth_states_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.auth_users(id);

ALTER TABLE ONLY public.auth_sessions
    ADD CONSTRAINT fk_auth_sessions_user_id FOREIGN KEY (user_id) REFERENCES public.auth_users(id);

ALTER TABLE ONLY public.auth_password_history
    ADD CONSTRAINT fk_password_history_user_id FOREIGN KEY (user_id) REFERENCES public.auth_users(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.auth_password_reset_tokens
    ADD CONSTRAINT fk_password_reset_tokens_user_id FOREIGN KEY (user_id) REFERENCES public.auth_users(id) ON DELETE CASCADE;
