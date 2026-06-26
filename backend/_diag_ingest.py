"""Throwaway diagnostic: inspect crawled content quality. Safe, read-only."""
import app.config as cfg
from sqlalchemy import create_engine, text

engine = create_engine(cfg.get_settings().sqlalchemy_url)
with engine.connect() as c:
    def q(sql):
        return list(c.execute(text(sql)))

    print("=== Website docs: title + locator (first 25) ===")
    rows = q(
        "SELECT id, title, source_locator FROM Documents "
        "WHERE source_type='Website' ORDER BY id"
    )
    for r in rows[:25]:
        print(r[0], "|", (r[1] or "")[:50], "|", r[2])
    print(f"... total website docs: {len(rows)}")

    print("\n=== Chunks per website document ===")
    for r in q(
        "SELECT d.source_locator, COUNT(c.id) "
        "FROM Documents d LEFT JOIN Chunks c ON c.document_id=d.id "
        "WHERE d.source_type='Website' GROUP BY d.source_locator ORDER BY COUNT(c.id) DESC"
    ):
        print(f"  {r[1]:>3} chunks  {r[0]}")

    print("\n=== Sample PSI chunk contents ===")
    for r in q(
        "SELECT TOP 10 c.document_id, c.heading_path, LEFT(c.content,220) AS body "
        "FROM Chunks c JOIN Documents d ON d.id=c.document_id "
        "WHERE d.source_locator LIKE '%PlantState%' OR d.source_locator LIKE '%PSI%'"
    ):
        print(f"doc {r[0]} | path={r[1]}")
        print("   ", repr(r[2]))

    print("\n=== Chunk length stats ===")
    print(q("SELECT AVG(LEN(content)), MIN(LEN(content)), MAX(LEN(content)) FROM Chunks"))

    print("\n=== Does any chunk mention 'event' or 'alarm' or 'sizing' or 'hardware'? ===")
    for kw in ("event", "alarm", "sizing", "hardware", "requirement", "install"):
        n = q(f"SELECT COUNT(*) FROM Chunks WHERE content LIKE '%{kw}%'")[0][0]
        print(f"  {kw:<12}: {n} chunks")
