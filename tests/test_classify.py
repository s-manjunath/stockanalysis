"""Cap category, sector and industry: made-up spreadsheet, fake Yahoo, no network."""
import io
import json
import zipfile
from xml.sax.saxutils import escape

from stocktracker.setup_symbols import FALLBACK_SYMBOLS, build_symbols

from stocktracker import config
from stocktracker import setup_symbols
from stocktracker.market.symbols import load_symbols
from test_onboarding import env, pages  # noqa: F401  (fixtures)

AMFI = [["Average Market Capitalization of listed companies"],
        ["Sr. No.", "Company name", "ISIN", "NSE Symbol", "Categorization as per SEBI Circular"],
        ["1", "Reliance", "INE002A01018", "RELIANCE", "Large Cap"],
        ["2", "Bharat Electronics", "INE263A01024", "OLDNAME", "Mid Cap"],  # renamed since
        ["3", "Infosys", "", "INFY", "Small Cap"]]


def xlsx(rows) -> bytes:
    """The smallest workbook read_xlsx needs: one sheet of inline strings."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    body = "".join(
        "<row>" + "".join(f'<c r="{"ABCDE"[i]}{n}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                          for i, v in enumerate(row)) + "</row>"
        for n, row in enumerate(rows, start=1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>')
    return out.getvalue()


def symbols(*names):
    return build_symbols({n: FALLBACK_SYMBOLS[n] for n in names})


def tech(symbol):
    return {"sector": "Technology", "industry": f"{symbol} industry"}


def test_cap_matched_by_isin_then_symbol_and_names_untouched():
    data = symbols("RELIANCE", "BEL", "INFY", "TCS")
    before = {s: (e["name"], list(e["aliases"])) for s, e in data.items()}
    done = setup_symbols.classify(data, {"BEL": "INE263A01024"}, *setup_symbols.parse_amfi(xlsx(AMFI)),
                                  profile=tech, say=lambda m: None)
    assert [data[s].get("cap") for s in ("RELIANCE", "BEL", "INFY", "TCS")] == [
        "Large Cap", "Mid Cap", "Small Cap", None]
    assert data["BEL"]["industry"] == "BEL industry" and done["industry"] == 4
    assert {s: (e["name"], e["aliases"]) for s, e in data.items()} == before


def test_run_again_asks_only_for_what_is_missing():
    data = symbols("RELIANCE", "BEL", "INFY")
    asked = []

    def flaky(symbol):
        asked.append(symbol)
        if symbol == "INFY":
            raise ConnectionError("throttled")
        return None if symbol == "BEL" else tech(symbol)  # None: Yahoo doesn't know it

    for _ in range(2):
        setup_symbols.classify(data, {}, {}, {}, profile=flaky, say=lambda m: None)
    assert asked == ["BEL", "INFY", "RELIANCE", "BEL", "INFY"]


def test_stops_after_repeated_failures():
    data = build_symbols(dict(list(FALLBACK_SYMBOLS.items())[:9]))
    asked = []

    def down(symbol):
        asked.append(symbol)
        raise ConnectionError("offline")

    setup_symbols.classify(data, {}, {}, {}, profile=down, say=lambda m: None)
    assert len(asked) == 5


def test_rebuild_keeps_the_fields(tmp_path, monkeypatch):
    path = tmp_path / "nse_symbols.json"
    monkeypatch.setattr(setup_symbols, "OUTPUT_PATH", path)
    old = build_symbols(FALLBACK_SYMBOLS)
    old["BEL"].update(isin="X", cap="Large Cap", sector="Industrials", industry="Aerospace & Defense")
    setup_symbols.save_symbols(old)
    assert setup_symbols.main(["--offline"]) == 0
    assert json.loads(path.read_text(encoding="utf-8"))["BEL"] == old["BEL"]


def test_board_rows_and_filters(pages):  # noqa: F811
    open_page, db = pages
    # `pages` points the app at a temporary symbols file; give one stock known values.
    data = load_symbols()
    data["RELIANCE"] = {**data["RELIANCE"], "cap": "Large Cap", "sector": "Energy", "industry": "Oil"}
    config.SYMBOLS_PATH.write_text(json.dumps(data), encoding="utf-8")

    at = open_page("ui/stock_board.py")
    [row] = at.session_state["board_summary"]["leaderboard"]
    assert (row["cap"], row["sector"], row["industry"]) == ("Large Cap", "Energy", "Oil")
    assert list(at.dataframe[0].value.columns[3:6]) == ["Cap", "Industry", "Sector"]
    at.multiselect(key="board_cap").select("Large Cap").run()
    assert len(at.dataframe[0].value) == 1
    assert at.multiselect(key="board_sector").options == ["Energy"]
