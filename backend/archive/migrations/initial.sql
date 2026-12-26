CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE archives (
 id bigserial PRIMARY KEY, title varchar(150) NOT NULL, analysis boolean NOT NULL DEFAULT false,
 gallery bigint NOT NULL DEFAULT 0, revision bigint NOT NULL DEFAULT 0,
 photo_days int CHECK(photo_days>0), unknown_days int CHECK(unknown_days>0),
 audit_days int CHECK(audit_days>0), quarantine_days int NOT NULL DEFAULT 7 CHECK(quarantine_days>0),
 backup_days int CHECK(backup_days>0)
);
CREATE TABLE memberships (
 archive_id bigint REFERENCES archives ON DELETE CASCADE, user_id int REFERENCES auth_user ON DELETE CASCADE,
 role text NOT NULL CHECK(role IN ('manager','editor','reader')), original boolean NOT NULL DEFAULT false,
 PRIMARY KEY(archive_id,user_id)
);
CREATE TABLE events (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL REFERENCES archives, title varchar(150) NOT NULL,
 day date NOT NULL, UNIQUE(archive_id,id)
);
CREATE TABLE employees (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL REFERENCES archives, name varchar(150) NOT NULL,
 code varchar(50) NOT NULL, department varchar(150) NOT NULL, archived boolean NOT NULL DEFAULT false,
 UNIQUE(archive_id,id), UNIQUE(archive_id,code)
);
CREATE TABLE batches (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL, event_id bigint NOT NULL, created timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(archive_id,event_id) REFERENCES events(archive_id,id), UNIQUE(archive_id,id)
);
CREATE TABLE photos (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL, event_id bigint NOT NULL, digest char(64) NOT NULL,
 original text NOT NULL UNIQUE, preview text, thumb text, width int, height int, created timestamptz NOT NULL DEFAULT now(),
 status text NOT NULL DEFAULT 'queued', error text NOT NULL DEFAULT '', generation bigint NOT NULL DEFAULT 1,
 FOREIGN KEY(archive_id,event_id) REFERENCES events(archive_id,id), UNIQUE(archive_id,id), UNIQUE(archive_id,digest)
);
CREATE TABLE event_photos (
 archive_id bigint NOT NULL, event_id bigint NOT NULL, photo_id bigint NOT NULL,
 FOREIGN KEY(archive_id,event_id) REFERENCES events(archive_id,id),
 FOREIGN KEY(archive_id,photo_id) REFERENCES photos(archive_id,id) ON DELETE CASCADE, PRIMARY KEY(event_id,photo_id)
);
CREATE TABLE items (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL, batch_id bigint NOT NULL, photo_id bigint,
 label varchar(250) NOT NULL, duplicate boolean NOT NULL, client_key varchar(100) NOT NULL, digest char(64) NOT NULL,
 FOREIGN KEY(archive_id,batch_id) REFERENCES batches(archive_id,id),
 FOREIGN KEY(archive_id,photo_id) REFERENCES photos(archive_id,id) ON DELETE SET NULL (photo_id),
 UNIQUE(batch_id,client_key)
);
CREATE INDEX ON items(photo_id);
CREATE TABLE clusters (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL, event_id bigint NOT NULL, version bigint NOT NULL DEFAULT 1,
 deferred boolean NOT NULL DEFAULT false, locked boolean NOT NULL DEFAULT false,
 FOREIGN KEY(archive_id,event_id) REFERENCES events(archive_id,id), UNIQUE(archive_id,id)
);
CREATE TABLE faces (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL, photo_id bigint NOT NULL, group_id bigint, employee_id bigint,
 box jsonb NOT NULL, crop text NOT NULL, quality real NOT NULL, manual boolean NOT NULL, ignored boolean NOT NULL DEFAULT false,
 version bigint NOT NULL DEFAULT 1, created timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(archive_id,photo_id) REFERENCES photos(archive_id,id) ON DELETE CASCADE,
 FOREIGN KEY(archive_id,group_id) REFERENCES clusters(archive_id,id),
 FOREIGN KEY(archive_id,employee_id) REFERENCES employees(archive_id,id),
 CHECK ((group_id IS NOT NULL)::int + (employee_id IS NOT NULL)::int + ignored::int = 1),
 UNIQUE(archive_id,id), UNIQUE(archive_id,id,employee_id)
);
CREATE INDEX ON faces(photo_id);
CREATE INDEX ON faces(group_id);
CREATE INDEX ON faces(archive_id,employee_id,photo_id);
CREATE TABLE embeddings (
 archive_id bigint NOT NULL, face_id bigint NOT NULL, model text NOT NULL, features vector(128) NOT NULL,
 FOREIGN KEY(archive_id,face_id) REFERENCES faces(archive_id,id) ON DELETE CASCADE, PRIMARY KEY(face_id,model)
);
CREATE TABLE exemplars (
 archive_id bigint NOT NULL, face_id bigint PRIMARY KEY, employee_id bigint NOT NULL, approved_by int NOT NULL,
 FOREIGN KEY(archive_id,face_id,employee_id) REFERENCES faces(archive_id,id,employee_id) ON DELETE CASCADE
);
CREATE TABLE rejections (
 archive_id bigint NOT NULL, face_id bigint NOT NULL, employee_id bigint NOT NULL, PRIMARY KEY(face_id,employee_id),
 FOREIGN KEY(archive_id,face_id) REFERENCES faces(archive_id,id) ON DELETE CASCADE,
 FOREIGN KEY(archive_id,employee_id) REFERENCES employees(archive_id,id) ON DELETE CASCADE
);
CREATE TABLE suggestions (
 archive_id bigint NOT NULL, face_id bigint PRIMARY KEY, employee_id bigint NOT NULL, gallery bigint NOT NULL,
 model text NOT NULL, score real NOT NULL,
 FOREIGN KEY(archive_id,face_id) REFERENCES faces(archive_id,id) ON DELETE CASCADE,
 FOREIGN KEY(archive_id,employee_id) REFERENCES employees(archive_id,id) ON DELETE CASCADE
);
CREATE TABLE history (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL REFERENCES archives, actor int NOT NULL, action text NOT NULL,
 created timestamptz NOT NULL DEFAULT now(), snapshot jsonb, undone boolean NOT NULL DEFAULT false,
 client_key varchar(100), fingerprint text, result jsonb, UNIQUE(archive_id,actor,client_key)
);
CREATE INDEX ON history(archive_id,id);
CREATE TABLE jobs (
 id bigserial PRIMARY KEY, archive_id bigint NOT NULL REFERENCES archives, kind text NOT NULL,
 target bigint NOT NULL, generation bigint NOT NULL, attempts int NOT NULL DEFAULT 0,
 token uuid, available timestamptz NOT NULL DEFAULT now(), created timestamptz NOT NULL DEFAULT now(),
 failed boolean NOT NULL DEFAULT false, UNIQUE(archive_id,kind,target,generation)
);
CREATE INDEX ON jobs(available,id) WHERE NOT failed;
CREATE TABLE workers (
 name text PRIMARY KEY, seen timestamptz NOT NULL DEFAULT now(), reason text NOT NULL, calibrated boolean NOT NULL
);
CREATE TABLE garbage (key text PRIMARY KEY);
