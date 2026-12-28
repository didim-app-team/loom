ALTER TABLE stores ADD COLUMN connection_url TEXT;
ALTER TABLE stores ADD COLUMN connection_user TEXT;
ALTER TABLE stores ADD COLUMN connection_secret BLOB;
ALTER TABLE stores DROP COLUMN dsn_env;
