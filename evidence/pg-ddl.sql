--
-- PostgreSQL database dump
--

-- Dumped from database version 16.9
-- Dumped by pg_dump version 16.9

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: site_audit_log_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.site_audit_log_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            RAISE EXCEPTION 'site_audit_log is append-only: % is not permitted', TG_OP
                USING ERRCODE = 'P0001';
        END;
        $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: site_application; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_application (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    applicant_name character varying(120) NOT NULL,
    applicant_email_hash character varying(64) NOT NULL,
    status character varying(20) DEFAULT 'active'::character varying NOT NULL,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone
);


--
-- Name: site_audit_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_audit_log (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    action character varying(80) NOT NULL,
    target_type character varying(40) NOT NULL,
    target_id uuid NOT NULL,
    before_hash character varying(64),
    after_hash character varying(64),
    ip_hash character varying(64) NOT NULL,
    self_review boolean DEFAULT false NOT NULL,
    detail jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: site_lead; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_lead (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    name character varying(120) NOT NULL,
    company character varying(200) NOT NULL,
    contact_hash character varying(64) NOT NULL,
    source character varying(40) DEFAULT 'website_form'::character varying NOT NULL,
    sync_status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    retry_count integer DEFAULT 0 NOT NULL,
    last_error text,
    last_attempt_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_site_lead_sync_status CHECK (((sync_status)::text = ANY ((ARRAY['pending'::character varying, 'syncing'::character varying, 'synced'::character varying, 'failed'::character varying])::text[])))
);


--
-- Name: site_media; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_media (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    page_id uuid,
    filename character varying(255) NOT NULL,
    content_type character varying(120) NOT NULL,
    size_bytes integer NOT NULL,
    storage_key character varying(255) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone
);


--
-- Name: site_page; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_page (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    slug character varying(120) NOT NULL,
    title character varying(200) NOT NULL,
    status character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    current_version_no integer DEFAULT 1 NOT NULL,
    published_version_no integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_site_page_status CHECK (((status)::text = ANY ((ARRAY['draft'::character varying, 'in_review'::character varying, 'approved'::character varying, 'rejected'::character varying, 'published'::character varying])::text[])))
);


--
-- Name: site_page_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_page_version (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    page_id uuid NOT NULL,
    version_no integer NOT NULL,
    title character varying(200) NOT NULL,
    body_md text DEFAULT ''::text NOT NULL,
    status character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    submitted_by uuid,
    submitted_at timestamp with time zone,
    reviewed_by uuid,
    reviewed_at timestamp with time zone,
    review_note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_site_page_version_status CHECK (((status)::text = ANY ((ARRAY['draft'::character varying, 'submitted'::character varying, 'approved'::character varying, 'rejected'::character varying, 'published'::character varying, 'superseded'::character varying])::text[])))
);


--
-- Name: site_permission; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_permission (
    name character varying(80) NOT NULL,
    description character varying(200) NOT NULL
);


--
-- Name: site_privacy_policy; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_privacy_policy (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    version character varying(32) NOT NULL,
    content_md text NOT NULL,
    effective_at timestamp with time zone NOT NULL,
    is_current boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone
);


--
-- Name: site_role; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_role (
    name character varying(40) NOT NULL,
    description character varying(200) NOT NULL
);


--
-- Name: site_role_permission; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_role_permission (
    role_name character varying(40) NOT NULL,
    permission_name character varying(80) NOT NULL
);


--
-- Name: site_visit_slot; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.site_visit_slot (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    label character varying(120) NOT NULL,
    starts_at timestamp with time zone NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    capacity integer DEFAULT 20 NOT NULL,
    is_open boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    deleted_at timestamp with time zone
);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: site_application site_application_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_application
    ADD CONSTRAINT site_application_pkey PRIMARY KEY (id);


--
-- Name: site_audit_log site_audit_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_audit_log
    ADD CONSTRAINT site_audit_log_pkey PRIMARY KEY (id);


--
-- Name: site_lead site_lead_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_lead
    ADD CONSTRAINT site_lead_pkey PRIMARY KEY (id);


--
-- Name: site_media site_media_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_media
    ADD CONSTRAINT site_media_pkey PRIMARY KEY (id);


--
-- Name: site_page site_page_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_page
    ADD CONSTRAINT site_page_pkey PRIMARY KEY (id);


--
-- Name: site_page_version site_page_version_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_page_version
    ADD CONSTRAINT site_page_version_pkey PRIMARY KEY (id);


--
-- Name: site_permission site_permission_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_permission
    ADD CONSTRAINT site_permission_pkey PRIMARY KEY (name);


--
-- Name: site_privacy_policy site_privacy_policy_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_privacy_policy
    ADD CONSTRAINT site_privacy_policy_pkey PRIMARY KEY (id);


--
-- Name: site_role_permission site_role_permission_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_role_permission
    ADD CONSTRAINT site_role_permission_pkey PRIMARY KEY (role_name, permission_name);


--
-- Name: site_role site_role_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_role
    ADD CONSTRAINT site_role_pkey PRIMARY KEY (name);


--
-- Name: site_visit_slot site_visit_slot_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_visit_slot
    ADD CONSTRAINT site_visit_slot_pkey PRIMARY KEY (id);


--
-- Name: site_privacy_policy uq_privacy_policy_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_privacy_policy
    ADD CONSTRAINT uq_privacy_policy_version UNIQUE (org_id, site_id, version);


--
-- Name: site_page_version uq_site_page_version_no; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_page_version
    ADD CONSTRAINT uq_site_page_version_no UNIQUE (page_id, version_no);


--
-- Name: ix_site_audit_log_org_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_site_audit_log_org_created ON public.site_audit_log USING btree (org_id, created_at);


--
-- Name: ix_site_audit_log_target; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_site_audit_log_target ON public.site_audit_log USING btree (target_type, target_id);


--
-- Name: ix_site_page_org_site; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_site_page_org_site ON public.site_page USING btree (org_id, site_id);


--
-- Name: ix_site_page_version_page; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_site_page_version_page ON public.site_page_version USING btree (page_id, version_no);


--
-- Name: uq_site_page_slug_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_site_page_slug_live ON public.site_page USING btree (org_id, site_id, slug) WHERE (deleted_at IS NULL);


--
-- Name: site_audit_log trg_site_audit_log_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_site_audit_log_append_only BEFORE DELETE OR UPDATE ON public.site_audit_log FOR EACH ROW EXECUTE FUNCTION public.site_audit_log_append_only();


--
-- Name: site_media site_media_page_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_media
    ADD CONSTRAINT site_media_page_id_fkey FOREIGN KEY (page_id) REFERENCES public.site_page(id) ON DELETE SET NULL;


--
-- Name: site_page_version site_page_version_page_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_page_version
    ADD CONSTRAINT site_page_version_page_id_fkey FOREIGN KEY (page_id) REFERENCES public.site_page(id) ON DELETE RESTRICT;


--
-- Name: site_role_permission site_role_permission_permission_name_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_role_permission
    ADD CONSTRAINT site_role_permission_permission_name_fkey FOREIGN KEY (permission_name) REFERENCES public.site_permission(name) ON DELETE CASCADE;


--
-- Name: site_role_permission site_role_permission_role_name_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.site_role_permission
    ADD CONSTRAINT site_role_permission_role_name_fkey FOREIGN KEY (role_name) REFERENCES public.site_role(name) ON DELETE CASCADE;


--
-- Name: SCHEMA public; Type: ACL; Schema: -; Owner: -
--

GRANT USAGE ON SCHEMA public TO site3099_app;


--
-- Name: TABLE site_application; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_application TO site3099_app;


--
-- Name: TABLE site_audit_log; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT ON TABLE public.site_audit_log TO site3099_app;


--
-- Name: TABLE site_lead; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_lead TO site3099_app;


--
-- Name: TABLE site_media; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_media TO site3099_app;


--
-- Name: TABLE site_page; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_page TO site3099_app;


--
-- Name: TABLE site_page_version; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_page_version TO site3099_app;


--
-- Name: TABLE site_permission; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.site_permission TO site3099_app;


--
-- Name: TABLE site_privacy_policy; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_privacy_policy TO site3099_app;


--
-- Name: TABLE site_role; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.site_role TO site3099_app;


--
-- Name: TABLE site_role_permission; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT ON TABLE public.site_role_permission TO site3099_app;


--
-- Name: TABLE site_visit_slot; Type: ACL; Schema: public; Owner: -
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.site_visit_slot TO site3099_app;


--
-- PostgreSQL database dump complete
--

