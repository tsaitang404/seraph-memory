-- Only future extraction transitions have an event trail. Do not backfill old jobs.
CREATE TABLE extraction_job_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 scope_id TEXT NOT NULL REFERENCES scopes(id),
 job_id TEXT NOT NULL REFERENCES jobs(id),
 event TEXT NOT NULL CHECK(event IN ('created','queued','claim','retry_wait','succeeded','failed','cancelled','superseded')),
 attempt INTEGER NOT NULL CHECK(attempt>=0),
 at REAL NOT NULL,
 error_code TEXT
);
CREATE INDEX extraction_job_events_job ON extraction_job_events(scope_id,job_id,sequence);
CREATE TRIGGER extraction_job_event_insert AFTER INSERT ON jobs
WHEN NEW.kind='knowledge.extract'
BEGIN
 INSERT INTO extraction_job_events(scope_id,job_id,event,attempt,at,error_code)
 VALUES (NEW.scope_id,NEW.id,'created',NEW.attempts,NEW.created_at,NEW.error_code);
END;
CREATE TRIGGER extraction_job_event_transition AFTER UPDATE ON jobs
WHEN NEW.kind='knowledge.extract' AND (NEW.state<>OLD.state OR NEW.attempts<>OLD.attempts)
BEGIN
 INSERT INTO extraction_job_events(scope_id,job_id,event,attempt,at,error_code)
 VALUES (NEW.scope_id,NEW.id,CASE WHEN NEW.state='running' THEN 'claim' ELSE NEW.state END,
         NEW.attempts,NEW.updated_at,NEW.error_code);
END;
CREATE TRIGGER immutable_extraction_job_events_update BEFORE UPDATE ON extraction_job_events
BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER immutable_extraction_job_events_delete BEFORE DELETE ON extraction_job_events
BEGIN SELECT RAISE(ABORT,'immutable record'); END;
CREATE TRIGGER "read_mutation_track_extraction_job_events_insert" AFTER INSERT ON "extraction_job_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_job_events','INSERT'); END;
CREATE TRIGGER "read_mutation_track_extraction_job_events_update" AFTER UPDATE ON "extraction_job_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_job_events','UPDATE'); END;
CREATE TRIGGER "read_mutation_track_extraction_job_events_delete" AFTER DELETE ON "extraction_job_events" BEGIN INSERT INTO read_mutation_events(table_name,operation) VALUES ('extraction_job_events','DELETE'); END;
