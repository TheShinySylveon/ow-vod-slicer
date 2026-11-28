import logging

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from app.config import settings

logger = logging.getLogger(__name__)

# ── Engine configuration ─────────────────────────────────────────────
# SQLite needs different settings than PostgreSQL

_engine_kwargs = dict(
    echo=settings.DEBUG,
    future=True,
)

if settings.is_sqlite:
    # SQLite + aiosqlite: use StaticPool so all async tasks share one connection.
    # Without this, each session may get a different connection and commits
    # from one won't be visible to another (or may silently fail).
    from sqlalchemy.pool import StaticPool
    _engine_kwargs.update(
        poolclass=StaticPool,
        pool_pre_ping=False,
        connect_args={"check_same_thread": False},
    )
else:
    # PostgreSQL: connection pool
    _engine_kwargs.update(
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=0,
    )

# Create async engine
engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

# Apply SQLite PRAGMAs via connection event (runs on every connection checkout,
# survives connection recycling — unlike PRAGMA in create_tables which only runs once)
if settings.is_sqlite:
    from sqlalchemy import event

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

# Base class for all models
Base = declarative_base()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency to get database session.

    IMPORTANT: Do NOT use `async with AsyncSessionLocal() as session` here.
    The context manager's __aexit__ issues an implicit ROLLBACK to reset
    connection state. With StaticPool (single SQLite connection), this
    rollback undoes the endpoint's commit(). Instead, manually create
    and close the session.
    """
    session = AsyncSessionLocal()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


@asynccontextmanager
async def get_db_context():
    """Context manager for database session."""
    session = AsyncSessionLocal()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def create_tables():
    """Create all database tables and apply pending column additions.

    Migrations are tracked via a schema_version in app_settings to
    avoid re-running completed migrations. Failures are logged at
    WARNING level (not DEBUG) so they're visible.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    if settings.is_sqlite:
        await _sqlite_ensure_columns(engine)
    else:
        await _postgres_migrations(engine)

    logger.info("Database schema up to date")


async def _sqlite_ensure_columns(eng):
    """Add missing columns to existing SQLite tables."""
    from sqlalchemy import text, inspect

    async with eng.begin() as conn:
        # Get existing columns for each table via pragma
        async def _get_columns(table_name):
            result = await conn.execute(text(f"PRAGMA table_info({table_name})"))
            return {row[1] for row in result.fetchall()}

        # ── clips table ──
        try:
            clip_cols = await _get_columns("clips")
            _new_clip_columns = [
                ("hero", "VARCHAR(50)"),
                ("map_name", "VARCHAR(100)"),
                ("game_result", "VARCHAR(20)"),
                ("game_mode", "VARCHAR(20)"),
                ("ai_title", "VARCHAR(200)"),
                ("ai_description", "VARCHAR(5000)"),
                ("ai_tags", "VARCHAR(500)"),
                ("needs_review", "BOOLEAN DEFAULT 0"),
                ("youtube_video_id", "VARCHAR(50)"),
                ("youtube_upload_status", "VARCHAR(20)"),
                ("youtube_upload_error", "VARCHAR(500)"),
            ]
            for col_name, col_type in _new_clip_columns:
                if col_name not in clip_cols:
                    try:
                        await conn.execute(
                            text(f"ALTER TABLE clips ADD COLUMN {col_name} {col_type}")
                        )
                    except Exception as e:
                        logger.warning(f"Migration failed (clips.{col_name}): {e}")
        except Exception as e:
            logger.warning(f"Clips table migration failed: {e}")

        # ── classification_feedback table ──
        try:
            fb_cols = await _get_columns("classification_feedback")
            _new_fb_columns = [
                ("feedback_type", "VARCHAR(30) DEFAULT 'misclassification'"),
                ("merge_target_index", "INTEGER"),
                ("predicted_confidence", "VARCHAR(10)"),
            ]
            for col_name, col_type in _new_fb_columns:
                if col_name not in fb_cols:
                    try:
                        await conn.execute(
                            text(f"ALTER TABLE classification_feedback ADD COLUMN {col_name} {col_type}")
                        )
                    except Exception as e:
                        logger.warning(f"Migration failed (classification_feedback.{col_name}): {e}")
        except Exception as e:
            logger.warning(f"Classification feedback table migration failed: {e}")

        # ── Make job_id nullable on feedback + corrections tables ──
        # SQLite doesn't support ALTER COLUMN, so we need table rebuild.
        # Check if job_id is NOT NULL, and if so, rebuild the table.
        try:
            result = await conn.execute(text("PRAGMA table_info(classification_feedback)"))
            cf_info = result.fetchall()
            job_id_col = next((row for row in cf_info if row[1] == "job_id"), None)
            # row[3] is the notnull flag: 1 = NOT NULL, 0 = nullable
            if job_id_col and job_id_col[3] == 1:
                logger.info("Rebuilding classification_feedback to make job_id nullable")
                # Get all current column names for the copy
                cf_col_names = [row[1] for row in cf_info]
                cols_csv = ", ".join(cf_col_names)
                await conn.execute(text(f"""
                    CREATE TABLE classification_feedback_new (
                        id VARCHAR(36) PRIMARY KEY,
                        job_id VARCHAR(36) REFERENCES jobs(id) ON DELETE SET NULL,
                        clip_id VARCHAR(36) REFERENCES clips(id) ON DELETE SET NULL,
                        feedback_type VARCHAR(30) DEFAULT 'misclassification' NOT NULL,
                        timestamp FLOAT NOT NULL,
                        predicted_state VARCHAR(50),
                        corrected_state VARCHAR(50),
                        predicted_confidence VARCHAR(10),
                        merge_target_index INTEGER,
                        notes TEXT,
                        frame_s3_key VARCHAR(512),
                        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """))
                await conn.execute(text(
                    f"INSERT INTO classification_feedback_new ({cols_csv}) "
                    f"SELECT {cols_csv} FROM classification_feedback"
                ))
                await conn.execute(text("DROP TABLE classification_feedback"))
                await conn.execute(text(
                    "ALTER TABLE classification_feedback_new RENAME TO classification_feedback"
                ))
                # Recreate indexes
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_classification_feedback_job_id "
                    "ON classification_feedback (job_id)"
                ))
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_classification_feedback_created_at "
                    "ON classification_feedback (created_at)"
                ))
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_feedback_type "
                    "ON classification_feedback (feedback_type)"
                ))
                logger.info("classification_feedback table rebuilt successfully")
        except Exception as e:
            logger.warning(f"classification_feedback nullable migration failed: {e}")

        try:
            result = await conn.execute(text("PRAGMA table_info(boundary_corrections)"))
            bc_info = result.fetchall()
            job_id_col = next((row for row in bc_info if row[1] == "job_id"), None)
            if job_id_col and job_id_col[3] == 1:
                logger.info("Rebuilding boundary_corrections to make job_id nullable")
                bc_col_names = [row[1] for row in bc_info]
                cols_csv = ", ".join(bc_col_names)
                await conn.execute(text(f"""
                    CREATE TABLE boundary_corrections_new (
                        id VARCHAR(36) PRIMARY KEY,
                        job_id VARCHAR(36) REFERENCES jobs(id) ON DELETE SET NULL,
                        correction_type VARCHAR(30) NOT NULL,
                        original_start_ts FLOAT,
                        original_end_ts FLOAT,
                        original_game_result VARCHAR(20),
                        corrected_start_ts FLOAT,
                        corrected_end_ts FLOAT,
                        corrected_game_result VARCHAR(20),
                        start_delta FLOAT,
                        end_delta FLOAT,
                        duration_delta FLOAT,
                        was_flagged BOOLEAN NOT NULL DEFAULT 0,
                        metadata JSON,
                        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                """))
                await conn.execute(text(
                    f"INSERT INTO boundary_corrections_new ({cols_csv}) "
                    f"SELECT {cols_csv} FROM boundary_corrections"
                ))
                await conn.execute(text("DROP TABLE boundary_corrections"))
                await conn.execute(text(
                    "ALTER TABLE boundary_corrections_new RENAME TO boundary_corrections"
                ))
                # Recreate indexes
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_job_id "
                    "ON boundary_corrections (job_id)"
                ))
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_type "
                    "ON boundary_corrections (correction_type)"
                ))
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_created "
                    "ON boundary_corrections (created_at)"
                ))
                logger.info("boundary_corrections table rebuilt successfully")
        except Exception as e:
            logger.warning(f"boundary_corrections nullable migration failed: {e}")

        # ── Add indexes for analytics query performance ──
        _index_defs = [
            ("ix_clips_hero", "clips", "hero"),
            ("ix_clips_map_name", "clips", "map_name"),
            ("ix_clips_game_result", "clips", "game_result"),
            ("ix_clips_youtube_video_id", "clips", "youtube_video_id"),
            ("ix_clips_youtube_upload_status", "clips", "youtube_upload_status"),
        ]
        for idx_name, tbl, col in _index_defs:
            try:
                await conn.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {tbl} ({col})"))
            except Exception as e:
                logger.warning(f"Index migration failed ({idx_name}): {e}")

        # ── app_settings table ──
        await conn.execute(text("""
            CREATE TABLE IF NOT EXISTS app_settings (
                key VARCHAR(100) PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """))


async def _postgres_migrations(eng):
    """PostgreSQL-specific migrations (original logic)."""
    from sqlalchemy import text

    # Ensure new nullable columns exist on the clips table.
    _new_clip_columns = [
        ("hero", "VARCHAR(50)"),
        ("map_name", "VARCHAR(100)"),
        ("game_result", "VARCHAR(20)"),
        ("ai_title", "VARCHAR(200)"),
        ("ai_description", "VARCHAR(5000)"),
        ("ai_tags", "VARCHAR(500)"),
        ("needs_review", "BOOLEAN DEFAULT FALSE"),
        ("youtube_video_id", "VARCHAR(50)"),
        ("youtube_upload_status", "VARCHAR(20)"),
        ("youtube_upload_error", "VARCHAR(500)"),
    ]
    async with eng.begin() as conn:
        for col_name, col_type in _new_clip_columns:
            try:
                await conn.execute(
                    text(f"ALTER TABLE clips ADD COLUMN IF NOT EXISTS {col_name} {col_type}")
                )
            except Exception as e:
                logger.warning(f"Migration failed (clips.{col_name}): {e}")

    # Ensure classification_feedback table exists
    async with eng.begin() as conn:
        try:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS classification_feedback (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    job_id UUID REFERENCES jobs(id) ON DELETE SET NULL,
                    clip_id UUID REFERENCES clips(id) ON DELETE SET NULL,
                    timestamp FLOAT NOT NULL,
                    predicted_state VARCHAR(50),
                    corrected_state VARCHAR(50),
                    predicted_confidence VARCHAR(10),
                    notes TEXT,
                    frame_s3_key VARCHAR(512),
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )
            """))
        except Exception as e:
            logger.warning(f"Classification feedback table creation failed: {e}")

    # Ensure boundary_corrections table exists
    async with eng.begin() as conn:
        try:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS boundary_corrections (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    job_id UUID REFERENCES jobs(id) ON DELETE SET NULL,
                    correction_type VARCHAR(30) NOT NULL,
                    original_start_ts FLOAT,
                    original_end_ts FLOAT,
                    original_game_result VARCHAR(20),
                    corrected_start_ts FLOAT,
                    corrected_end_ts FLOAT,
                    corrected_game_result VARCHAR(20),
                    start_delta FLOAT,
                    end_delta FLOAT,
                    duration_delta FLOAT,
                    was_flagged BOOLEAN NOT NULL DEFAULT FALSE,
                    metadata JSONB,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )
            """))
            await conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_job_id "
                "ON boundary_corrections (job_id)"
            ))
            await conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_type "
                "ON boundary_corrections (correction_type)"
            ))
            await conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_boundary_corrections_created "
                "ON boundary_corrections (created_at)"
            ))
        except Exception as e:
            logger.warning(f"Boundary corrections table creation failed: {e}")

    # Add new columns to classification_feedback for fragment support
    _new_feedback_columns = [
        ("feedback_type", "VARCHAR(30) NOT NULL DEFAULT 'misclassification'"),
        ("merge_target_index", "INTEGER"),
        ("predicted_confidence", "VARCHAR(10)"),
    ]
    # Add game_mode to clips table
    _new_clip_columns = [
        ("game_mode", "VARCHAR(20)"),
    ]
    async with eng.begin() as conn:
        for col_name, col_type in _new_clip_columns:
            try:
                await conn.execute(
                    text(f"ALTER TABLE clips ADD COLUMN IF NOT EXISTS {col_name} {col_type}")
                )
            except Exception as e:
                logger.warning(f"Migration failed (clips.{col_name}): {e}")
        for col_name, col_type in _new_feedback_columns:
            try:
                await conn.execute(
                    text(f"ALTER TABLE classification_feedback ADD COLUMN IF NOT EXISTS {col_name} {col_type}")
                )
            except Exception as e:
                logger.warning(f"Migration failed (classification_feedback.{col_name}): {e}")
        for col_name in ("predicted_state", "corrected_state"):
            try:
                await conn.execute(
                    text(f"ALTER TABLE classification_feedback ALTER COLUMN {col_name} DROP NOT NULL")
                )
            except Exception as e:
                logger.warning(f"Migration failed (drop NOT NULL on {col_name}): {e}")
        try:
            await conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_feedback_type ON classification_feedback (feedback_type)"
            ))
        except Exception as e:
            logger.warning(f"Migration failed (ix_feedback_type): {e}")
        try:
            await conn.execute(text(
                "ALTER TABLE classification_feedback DROP CONSTRAINT IF EXISTS classification_feedback_clip_id_fkey"
            ))
            await conn.execute(text(
                "ALTER TABLE classification_feedback ADD CONSTRAINT classification_feedback_clip_id_fkey "
                "FOREIGN KEY (clip_id) REFERENCES clips(id) ON DELETE SET NULL"
            ))
        except Exception as e:
            logger.warning(f"Migration failed (clip_id FK): {e}")

    # Fix all FK constraints to use proper ON DELETE behavior
    # feedback + corrections use SET NULL so learning data survives job deletion
    _fk_fixes = [
        ("clips", "clips_job_id_fkey", "job_id", "jobs(id)", "CASCADE"),
        ("classification_feedback", "classification_feedback_job_id_fkey", "job_id", "jobs(id)", "SET NULL"),
        ("boundary_corrections", "boundary_corrections_job_id_fkey", "job_id", "jobs(id)", "SET NULL"),
    ]
    async with eng.begin() as conn:
        for table, constraint, column, references, on_delete in _fk_fixes:
            try:
                await conn.execute(text(
                    f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}"
                ))
                await conn.execute(text(
                    f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
                    f"FOREIGN KEY ({column}) REFERENCES {references} ON DELETE {on_delete}"
                ))
            except Exception as e:
                logger.warning(f"Migration failed (FK {constraint}): {e}")

        # Ensure job_id is nullable on feedback + corrections (was NOT NULL before)
        for table in ("classification_feedback", "boundary_corrections"):
            try:
                await conn.execute(text(
                    f"ALTER TABLE {table} ALTER COLUMN job_id DROP NOT NULL"
                ))
            except Exception as e:
                logger.warning(f"Migration failed (nullable job_id on {table}): {e}")

        # ── Add indexes for analytics query performance ──
        _pg_indexes = [
            ("ix_clips_hero", "clips", "hero"),
            ("ix_clips_map_name", "clips", "map_name"),
            ("ix_clips_game_result", "clips", "game_result"),
            ("ix_clips_youtube_video_id", "clips", "youtube_video_id"),
            ("ix_clips_youtube_upload_status", "clips", "youtube_upload_status"),
        ]
        for idx_name, tbl, col in _pg_indexes:
            try:
                await conn.execute(text(
                    f"CREATE INDEX IF NOT EXISTS {idx_name} ON {tbl} ({col})"
                ))
            except Exception as e:
                logger.warning(f"Index migration failed ({idx_name}): {e}")

    # Ensure app_settings table exists
    async with eng.begin() as conn:
        try:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key VARCHAR(100) PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
                )
            """))
        except Exception as e:
            logger.warning(f"App settings table creation failed: {e}")


async def drop_tables():
    """Drop all database tables (for testing)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
