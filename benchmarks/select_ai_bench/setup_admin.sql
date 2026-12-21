-- Setup of Select AI for the comparison with text2sql-core: run it ONCE as ADMIN.
--
-- Replace T2S_TEST with your data DB user (T2S_DATA_DB_USER in .env).
-- Then choose ONE of the two ways to reach OCI Generative AI (A or B).

-- Select AI: only ADMIN has it by default.
GRANT EXECUTE ON DBMS_CLOUD_AI TO T2S_TEST;
-- Needed by object_list_mode = automated: Select AI builds its vector index with a pipeline.
GRANT EXECUTE ON DBMS_CLOUD_PIPELINE TO T2S_TEST;

-- Quota for the vector index that Select AI builds on the table metadata
-- (object_list_mode = automated); skip it if the user already has enough quota on DATA.
-- ALTER USER T2S_TEST QUOTA UNLIMITED ON DATA;

-- A) Resource principal (recommended: no key is stored in the database).
--    It creates the credential OCI$RESOURCE_PRINCIPAL for the user.
--    It also needs, in OCI IAM (set them in the console):
--      - a dynamic group with the rule  resource.id = '<OCID of this Autonomous Database>'
--      - a policy:  allow dynamic-group <group> to use generative-ai-family
--                   in compartment <compartment of Generative AI>
--    The policy can take a few minutes to apply (the token is cached for two hours).
EXEC DBMS_CLOUD_ADMIN.ENABLE_RESOURCE_PRINCIPAL(username => 'T2S_TEST');

-- B) OCI API signing key (the private key must have no passphrase).
--    Run it AS T2S_TEST, not as ADMIN, and set credential = "T2S_OCI_KEY" in
--    select_ai.toml. Never commit the key or this block filled in.
-- BEGIN
--   DBMS_CLOUD.CREATE_CREDENTIAL(
--     credential_name => 'T2S_OCI_KEY',
--     user_ocid       => '<user OCID>',
--     tenancy_ocid    => '<tenancy OCID>',
--     private_key     => '<private key, without header and footer lines>',
--     fingerprint     => '<fingerprint>');
-- END;
-- /
