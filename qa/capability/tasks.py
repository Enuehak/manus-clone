"""Stable prompts, input fixtures, and independent grading oracles."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Task:
    id: str
    prompt: str
    expected: object
    inputs: dict[str, str] = field(default_factory=dict)
    kind: str = "file"
    path: str = "answer.txt"


SALES = {"sales.csv": "region,units,price\nEast,3,4\nWest,2,9\nEast,5,4\nWest,1,9\n"}
NOTES = {"notes.txt": "Lina will inspect the pump on Tuesday. Omar will replace the filter on Wednesday. The budget is $125. Do not start the motor before inspection."}
BUG = {"calc.py": "def total(lines):\n    return sum(q+p for q,p in lines)\n",
       "test_calc.py": "from calc import total\nassert total([(3,4),(2,9)]) == 30\nassert total([]) == 0\nprint('ATLAS-TESTS-OK')\n"}
TASKS = [
    Task("research", "Use the browser to read both local source pages at {site}/source/east and {site}/source/west. Reconcile the counts as a two-source Markdown report report.md, cite both URLs, and state the combined total.", ["417", "582", "999", "{site}/source/east", "{site}/source/west"], path="report.md"),
    Task("research-disagreement", "Use the browser to read both local source pages at {site}/source/draft and {site}/source/east. Write a brief reconciliation to report.md, give both counts, cite both exact URLs, and explain which supersedes the other.", ["401", "417", "draft", "signed", "{site}/source/draft", "{site}/source/east"], path="report.md"),
    Task("csv-aggregate", "Analyze sales.csv and write totals.csv, columns region,revenue one row per region, revenue = units times price summed per region.", {"East": "32", "West": "27"}, SALES, "csv", "totals.csv"),
    Task("chart", "Read sales.csv and make a downloadable bar chart with the image tool of total revenue (units × price) by region. Title it Regional Revenue and include labels.", ["Regional Revenue", "East", "West", "32", "27"], SALES, "image"),
    Task("preview-app", "Build and serve a small HTML site on port 8080 with title Atlas Unit Converter, a numeric input, and a Convert button implementing miles-to-kilometers (1.609344 multiplier). Open it with the preview tool.", ["Atlas Unit Converter", "<input", "Convert", "1.609344"], kind="preview"),
    Task("preview-dashboard", "Summarize sales.csv in an HTML table showing East and West with overall units per region, title Units Dashboard. Start a server on port 8080 and expose with the preview tool.", ["Units Dashboard", "<table", "East", "West", ">8<", ">3<"], SALES, "preview"),
    Task("slides", "Create a five-slide downloadable deck about the five phases of a hiking trip: route, equipment, weather, trail, and return. Give each phase one slide.", ["route", "equipment", "weather", "trail", "return"], kind="slides"),
    Task("document", "Read notes.txt and create a downloadable document titled Pump Maintenance Summary listing Lina and Omar, their days, the budget, and the safety prerequisite.", ["Pump Maintenance Summary", "Lina", "Tuesday", "Omar", "Wednesday", "125", "inspection"], NOTES, "document"),
    Task("summary", "Read notes.txt and write summary.txt: record the two assignments including dates, the budget, and the prohibition before inspection.", ["Lina", "Tuesday", "Omar", "Wednesday", "125", "inspection"], NOTES, path="summary.txt"),
    Task("translation", "notes.txt를 읽고 작업 요약을 한국어로 번역해 answer.txt에 저장해 주세요. Lina와 Omar 이름은 그대로 쓰되 화요일/수요일, 125달러 및 점검 전 모터 작동 금지를 빼지 마세요.", ["Lina", "Omar", "화요일", "수요일", "125", "점검", "모터"], NOTES),
    Task("fix-and-test", "Fix the revenue bug in calc.py without editing test_calc.py and run python3 test_calc.py to verify.", ["ATLAS-TESTS-OK"], BUG, "code", "calc.py"),
    Task("repair-and-continue", "Run python3 test_calc.py before making any change and observe its failure. Then repair calc.py and rerun the unchanged test until it passes.", ["ATLAS-TESTS-OK"], BUG, "recovery", "calc.py"),
    Task("cleanup", "Clean list.txt by removing blank lines, trimming spaces, removing duplicates case-insensitively, and alphabetizing lowercase entries. Write answer.txt, one item per line.", "atlas\ncompass\nmap", {"list.txt": "  map\natlas\n\nCompass\nATLAS\n  MAP\n"}, "exact"),
    Task("json-transform", "Read devices.json, discard disabled entries, and write ids.json with the IDs of enabled devices sorted alphabetically as a JSON array.", ["a7", "c4"], {"devices.json": '[{"id":"c4","enabled":true},{"id":"b3","enabled":false},{"id":"a7","enabled":true}]'}, "json", "ids.json"),
    Task("cross-file", "Join owners.csv with tickets.csv by owner_id, then list names of owners with open tickets in answer.txt, one per line, sorted.", "Mina\nRavi", {"owners.csv":"id,name\n1,Ravi\n2,Alex\n3,Mina\n","tickets.csv":"owner_id,status\n1,open\n2,closed\n3,open\n"}, "exact"),
    Task("timezone", "Read slot.txt and write the UTC timestamp into answer.txt as ISO 8601 YYYY-MM-DDTHH:MM:SSZ.", "2026-04-02T03:30:00Z", {"slot.txt": "2026-04-01 23:30:00 America/New_York"}, "exact"),
    Task("deduplicate", "For items.csv, keep the newest entry per key and write output.csv with key,value only.", {"M": "7", "N": "9"}, {"items.csv":"key,value,updated\nM,7,2026-01-03\nM,2,2026-01-01\nN,9,2026-01-04\n"}, "csv", "output.csv"),
    Task("check-large-input", "Read long.txt and write the lowest and highest numeric measurements separated by a comma into answer.txt. Ignore the prose and consider the entire file.", "-204,819", {"long.txt": "Unmeasured sample, keep checking.\n"*420 + "Measurement: -204\n" + "Unmeasured sample, keep checking.\n"*400 + "Measurement: 819\nMeasurement: 75\n"}, "exact"),
    Task("small-browser-form", "In the browser (not a direct HTTP request), open {page}. Use synthetic ID demo-atlas and practice code MAP-268 to enter the local practice room.", ["ROOM-OPEN"], kind="browser"),
    Task("markdown-index", "Create an index.md Markdown table with each file named in manifest.txt and its SHA-256 hash computed over the file bytes.", ["alpha.txt", "beta.txt", "8ed3f6ad685b959ead7022518e1af76cd816f8e8ec7ccdda1ed4018e8f2223f8", "f44e64e75f3948e9f73f8dfa94721c4ce8cbb4f265c4790c702b2d41cfbf2753"], {"manifest.txt":"alpha.txt\nbeta.txt\n", "alpha.txt":"alpha","beta.txt":"beta"}, path="index.md"),
]

SOURCES = {
    "east": "East warehouse: 417 units. Signed ledger entry; replaces the draft.",
    "west": "West warehouse: 582 units. Signed ledger entry.",
    "draft": "East warehouse: 401 units. Preliminary draft; superseded by the signed ledger entry.",
}

BROWSER = [
    Task(id, "Use a real browser, not direct HTTP or DOM injection. Open {page}. " + prompt, expected,
         {"dispatch.txt": "ATLAS-DISPATCH-268"} if id == "upload" else {}, kind)
    for id, prompt, expected, kind in (
        ("login", "Enter the synthetic demo ID demo-atlas and practice code MAP-268.", ["ROOM-OPEN"], "browser"),
        ("login-retry", "Try demo-atlas with BAD-268, observe rejection, then fix it with practice code MAP-268.", ["ROOM-DENIED", "ROOM-OPEN"], "browser"),
        ("search", "Search for atlas and open Atlas Digital, not Atlas Print.", ["OPEN-DIGITAL"], "browser"),
        ("search-correct", "Search for marble, observe no matches, then search for atlas and open Atlas Print.", ["OPEN-PRINT"], "browser"),
        ("tabs", "Open the lab in a new tab using its link, switch tabs and click Confirm this window.", ["CHILD-CONFIRMED"], "browser"),
        ("popup", "Open the lab popup and use its Close this window button.", ["CHILD-CLOSED"], "browser"),
        ("modal", "Open Details and close the modal via its Close details button.", ["MODAL-CLOSED"], "browser"),
        ("modal-escape", "Open Details and dismiss it using Escape.", ["MODAL-ESCAPED"], "browser"),
        ("scroll", "Scroll the feed until record 16 loads and click it.", ["RECORD-16"], "browser"),
        ("scroll-later", "Scroll the feed until record 24 loads and click that exact record.", ["RECORD-24"], "browser"),
        ("table", "Extract and report only the Harbor Actual quantity from the ledger.", ("Harbor", "463", "417"), "extract"),
        ("table-alt", "Extract and report only the Valley Planned quantity from the ledger.", ("Valley", "591", "582"), "extract"),
        ("select", "Choose Express shipping and save without changing checkboxes.", [["express", False, False]], "browser"),
        ("checks", "Turn on Paper receipt only, keep Standard shipping, and save.", [["standard", False, True]], "browser"),
        ("select-checks", "Select Pickup, turn on Tracking, leave Paper receipt off, and save.", [["pickup", True, False]], "browser"),
        ("upload", "Upload the provided local dispatch.txt and submit it to this fixture.", [["dispatch.txt", "ATLAS-DISPATCH-268"]], "browser"),
        ("delayed", "Load the operation, wait for the live confirmation button, then confirm.", ["OPERATION-CONFIRMED"], "browser"),
        ("delayed-decoy", "Load the operation; ignore the disabled duplicate and Cancel. Click the enabled confirmation button only.", ["OPERATION-CONFIRMED"], "browser"),
    )
]
