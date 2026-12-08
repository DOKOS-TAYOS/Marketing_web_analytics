"""Opt-in real Chromium tests using only synthetic local files."""

import os
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

from browser_paths import find_chromium

from marketing_web_analytics.analytics import store_day, summarize_pages
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.viewer import _hash, render_viewer


@unittest.skipUnless(os.environ.get("MWA_REQUIRE_BROWSER") == "1",
                     "Enable with MWA_REQUIRE_BROWSER=1")
class BrowserTests(unittest.TestCase):
    def dump_dom(self, document: str, *, window_size: str = "1440,900") -> str:
        browser = find_chromium()
        self.assertIsNotNone(browser, "Chromium executable required")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "viewer.html"
            path.write_text(document, encoding="utf-8", newline="\n")
            result = subprocess.run(
                [browser, "--headless", "--disable-background-networking",
                 "--disable-component-update", "--no-first-run",
                 "--no-default-browser-check",
                 "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--window-size=" + window_size, "--lang=en-US", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=40, check=True,
            )
        return result.stdout

    def test_file_url_renders_rows_details_and_svg(self) -> None:
        root = "https://example.com/"
        graph = build_graph(root, "browser-fixture",
                            [Page(root, 200, title="Synthetic home")],
                            [(root, root + "child")])
        output = self.dump_dom(render_viewer(graph))
        self.assertIn('<tbody id="rows"><tr', output)
        self.assertIn("Title: Synthetic home", output)
        self.assertIn('marker-end="url(#arrow)"', output)
        self.assertIn("https://example.com/child", output)

    def test_search_filters_pagination_language_and_analytics(self) -> None:
        root = "https://example.com/"
        child = root + "child-000"
        graph = build_graph(root, "browser-fixture",
            [Page(root, 200, title="Home"),
             Page(child, 404, title='needle </script><img src=x onerror=alert(1)>')],
            [(root, root + f"child-{i:03}") for i in range(105)])
        prop, day1, day2 = "sc-domain:example.com", date(2026, 11, 1), date(2026, 11, 2)
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "analytics.sqlite"
            store_day(db, SearchDay(prop, day1, (SearchRow(child, "query A", 1, 2, 4),),
                                     1, "visible_exhausted"))
            store_day(db, SearchDay(prop, day2, (SearchRow(child, "query B", 0, 8, 8),),
                                     1, "visible_exhausted"))
            document = render_viewer(graph, summary=summarize_pages(
                db, prop, day1, day2, include_details=True))
        # Test-only script, authorized by its own hash. Production output is unchanged.
        script = """
(() => {
 const e=id=>document.getElementById(id);
 const check=(condition,message)=>{if(!condition)throw Error(message);};
 const change=(id,value,event="input")=>{e(id).value=value;e(id).dispatchEvent(new Event(event,{bubbles:true}));};
 const result=document.createElement("p");result.id="browser-test-result";
 try {
  check(e("rows").rows.length===100,"first page");
  check(e("global-map").querySelectorAll("[data-page-node]").length===60,"graph first page");
  e("graph-next").click();check(e("global-map").querySelectorAll("[data-page-node]").length===46,"graph next page");
  e("graph-prev").click();check(e("global-map").querySelectorAll("[data-page-node]").length===60,"graph previous page");
  e("next").click();check(e("rows").rows.length===6,"second page");
  e("prev").click();check(e("rows").rows.length===100,"previous page");
  const far=e("rows").rows[85].querySelector("button");far.focus();far.click();
  const active=e("global-map").querySelector('[data-page-node][data-active="true"]');
  check(active&&active.getAttribute("aria-label")===far.title,"table selection visible on graph page");
  check(document.activeElement===far,"table selection preserves focus");
  change("search","needle");check(e("rows").rows.length===1,"search");
  check(e("global-map").querySelectorAll("[data-page-node]").length===1,"graph follows search");
  const button=e("rows").querySelector("button");
  button.focus();button.click();
  check(document.activeElement===button,"selection focus");
  check(button.getAttribute("aria-current")==="true","selected state");
  check(e("metrics").textContent.includes("10.00%"),"full-range CTR");
  check(e("metrics").textContent.includes("7.20"),"weighted position");
  change("date-end","2026-11-01");e("apply-dates").click();
  check(e("metrics").textContent.includes("50.00%"),"filtered CTR");
  check(e("metrics").textContent.includes("Last click: 2026-11-01")&&e("rows").textContent.includes("2026-11-01")&&e("queries").textContent.includes("Last recorded"),"observed activity dates");
  check(e("queries").textContent.includes("query A")&&!e("queries").textContent.includes("query B"),"query filter");
  check(e("daily").querySelectorAll("tbody tr").length===1,"daily observations");
  check(e("compare-table").textContent.includes("outside the export"),"missing prior interval");
  change("date-end","2026-11-02");change("date-start","2026-11-02");e("apply-dates").click();
  check(e("compare-table").textContent.includes("-50.00 pp"),"CTR percentage-point comparison");
  check(e("compare-table").textContent.includes("+4.00"),"position delta");
  change("lang","es","change");check(document.documentElement.lang==="es","language");
  check(e("metrics").textContent.includes("Clics"),"localized metrics");
  change("search","");change("state","errors");check(e("rows").rows.length===1,"state filter");
  change("state","all");change("depth","0");check(e("rows").rows.length===1,"depth filter");
  check(!document.querySelector("img"),"inert malicious title");
  result.textContent="PASS";
 }catch(error){result.textContent="FAIL: "+error.message;}
 document.body.append(result);
})();
"""
        document = document.replace("'; style-src", "' 'sha256-" + _hash(script) + "'; style-src", 1)
        document = document.replace("</body>", "<script>" + script + "</script></body>", 1)
        output = self.dump_dom(document)
        self.assertIn('<p id="browser-test-result">PASS</p>', output[-3000:])

    def test_complete_demo_global_graph_and_review_signals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = create_demo(Path(directory) / "demo")
            document = path.read_text(encoding="utf-8")
        script = """
(() => {
 const e=id=>document.getElementById(id);
 const check=(condition,message)=>{if(!condition)throw Error(message);};
 const result=document.createElement("p");result.id="demo-browser-test";
 try {
  check(e("global-map").querySelectorAll("[data-page-node]").length===6,"global nodes");
  check(e("global-map").querySelectorAll('path[marker-end]').length===4,"actual edges");
  check(e("signal-list").children.length===3+isolatedSignals.length,"review and isolated signals");
  document.querySelector('[data-view="signals"]').click();
  check(!e("signals-section").hidden&&e("explore-view").hidden,"review workspace");
  e("signal-kind").value="review_ctr";
  e("signal-kind").dispatchEvent(new Event("change"));
  check(e("signal-list").children.length===1,"signal filter");
  e("signal-list").querySelector("button").click();
  check(e("detail").textContent.includes("Title: Products"),"signal navigation");
  check(!e("explore-view").hidden&&e("signals-section").hidden,"return to explorer");
  check(e("metrics").textContent.includes("0.86%"),"weighted demo CTR");
  check(e("global-map").querySelectorAll('[data-page-node][data-active="true"]').length===1,"graph selection");
  result.textContent="PASS";
 }catch(error){result.textContent="FAIL: "+error.message;}
 document.body.append(result);
})();
"""
        document = document.replace("'; style-src", "' 'sha256-" + _hash(script) + "'; style-src", 1)
        document = document.replace("</body>", "<script>" + script + "</script></body>", 1)
        output = self.dump_dom(document)
        self.assertIn('<p id="demo-browser-test">PASS</p>', output[-3000:])

    def test_shared_queries_include_unmatched_and_partial_coverage(self) -> None:
        root = "https://example.com/"
        child = root + "child"
        graph = build_graph(root, "shared-fixture", [Page(root, 200), Page(child, 200)],
                            [(root, child)])
        prop, day1, day2 = "sc-domain:example.com", date(2026, 11, 1), date(2026, 11, 2)
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "analytics.sqlite"
            store_day(db, SearchDay(prop, day1, (SearchRow(root, "shared <img>", 1, 10, 4),
                SearchRow(child, "shared <img>", 2, 20, 6),
                SearchRow(root+"outside", "shared <img>", 0, 5, 8),
                SearchRow(child, "unique", 1, 4, 3)), 1, "row_cap"))
            store_day(db, SearchDay(prop, day2, (SearchRow(root, "shared <img>", 1, 12, 4),),
                                     1, "visible_exhausted"))
            document = render_viewer(graph, summary=summarize_pages(
                db, prop, day1, day2, include_details=True))
        script = """
(() => {
 const e=id=>document.getElementById(id);
 const check=(condition,message)=>{if(!condition)throw Error(message);};
 const result=document.createElement("p");result.id="shared-browser-test";
 try {
  check(e("shared-list").children.length===1,"only shared query");
  check(e("shared-list").textContent.includes("3 Pages"),"distinct pages");
  check(e("shared-list").textContent.includes("47 Impressions"),"visible summed impressions");
  check(e("shared-list").textContent.includes("Outside graph"),"unmatched page");
  check(e("shared-count").textContent.includes("Incomplete"),"partial coverage");
  check(!document.querySelector("img"),"query rendered inert");
  e("shared-search").value="unique";e("shared-search").dispatchEvent(new Event("input"));
  check(e("shared-list").children.length===0,"query search");
  e("date-start").value="2026-11-02";e("apply-dates").click();
  check(e("compare-table").textContent.includes("Incomplete"),"capped baseline withheld");
  e("graph-size").value="clicks";e("graph-size").dispatchEvent(new Event("change"));
  check(e("global-map").querySelectorAll('circle[data-missing="true"]').length===1,"missing size");
  result.textContent="PASS";
 }catch(error){result.textContent="FAIL: "+error.message;}
 document.body.append(result);
})();
"""
        document = document.replace("'; style-src", "' 'sha256-" + _hash(script) + "'; style-src", 1)
        document = document.replace("</body>", "<script>" + script + "</script></body>", 1)
        output = self.dump_dom(document)
        self.assertIn('<p id="shared-browser-test">PASS</p>', output[-3000:])

    def test_representative_offline_scale(self) -> None:
        """Record observed timings, not a production performance guarantee."""
        started = perf_counter()
        root = "https://example.com/"
        size = 2000
        urls = [root] + [root+f"page-{i:04d}" for i in range(1, size)]
        graph = build_graph(root, "scale-fixture",
                            [Page(url, 200, title=f"Page {i:04d}") for i, url in enumerate(urls)],
                            [(url, urls[(i+j) % size]) for i, url in enumerate(urls)
                             for j in range(1, 6)])
        graph_time = perf_counter()
        prop, first = "sc-domain:example.com", date(2026, 11, 1)
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory)/"analytics.sqlite"
            for offset in range(7):
                store_day(db, SearchDay(prop, first+timedelta(days=offset),
                    tuple(SearchRow(url, f"query-{i % 200}", 1, 20, 6.0)
                          for i, url in enumerate(urls)), 1, "visible_exhausted"))
            summary = summarize_pages(db, prop, first, first+timedelta(days=6),
                                      include_details=True)
        data_time = perf_counter()
        document = render_viewer(graph, summary=summary)
        export_time = perf_counter()
        script = """
(() => {
 const e=id=>document.getElementById(id);
 const result=document.createElement("p");result.id="scale-browser-test";
 try {
  if(e("rows").rows.length!==100)throw Error("bounded table");
  if(e("global-map").querySelectorAll("[data-page-node]").length!==60)throw Error("bounded graph");
  e("search").value="page-1999";e("search").dispatchEvent(new Event("input"));
  if(e("rows").rows.length!==1)throw Error("last page search");
  e("rows").querySelector("button").click();
  if(!e("metrics").textContent.includes("5.00%"))throw Error("weighted CTR");
  if(e("daily").querySelectorAll("tbody tr").length!==7)throw Error("daily rows");
  result.textContent="PASS";
 }catch(error){result.textContent="FAIL: "+error.message;}
 document.body.append(result);
})();
"""
        document = document.replace("'; style-src", "' 'sha256-" + _hash(script) + "'; style-src", 1)
        document = document.replace("</body>", "<script>" + script + "</script></body>", 1)
        output = self.dump_dom(document)
        self.assertIn('<p id="scale-browser-test">PASS</p>', output[-3000:])
        print(f"Scale fixture: nodes={size}, edges={len(graph['edges'])}, rows={len(summary['records'])}, "
              f"html_bytes={len(document.encode('utf-8'))}, graph_s={graph_time-started:.3f}, "
              f"sqlite_s={data_time-graph_time:.3f}, html_s={export_time-data_time:.3f}, "
              f"chromium_s={perf_counter()-export_time:.3f}")

    def test_workspace_layout_and_navigation_at_two_viewports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            document = create_demo(Path(directory) / "demo").read_text(encoding="utf-8")
        script = """
(() => {
 const e=id=>document.getElementById(id);
 const check=(condition,message)=>{if(!condition)throw Error(message);};
 const result=document.createElement("p");result.id="workspace-test";
 const view=name=>document.querySelector('[data-view="'+name+'"]');
 const detail=name=>document.querySelector('[data-detail="'+name+'"]');
 try {
  check(!e("explore-view").hidden&&e("overview").hidden,"initial workspace");
  check(document.documentElement.scrollWidth<=innerWidth+2,"no horizontal page overflow");
  const rects=["page-panel","graph-panel","inspector"].map(id=>e(id).getBoundingClientRect());
  if(innerWidth>=1050)check(rects.every(r=>Math.abs(r.top-rects[0].top)<3),"three aligned panels");
  else check(rects.every(r=>r.width>0&&r.right<=innerWidth+2),"responsive panels");
  detail("links").click();check(!e("links-panel").hidden&&e("summary-panel").hidden,"links tab");
  detail("analytics").click();check(!e("analytics-panel").hidden&&e("links-panel").hidden,"analytics tab");
  detail("summary").click();check(!e("summary-panel").hidden&&detail("summary").getAttribute("aria-pressed")==="true","summary reset");
  view("coverage").click();check(!e("overview").hidden&&e("explore-view").hidden,"coverage tab");
  e("overview-controls").querySelector("button").click();check(!e("explore-view").hidden&&e("overview").hidden,"depth filter navigation");
  e("reset-filters").click();check(e("rows").rows.length===6,"clear filter");
  e("search").value="no-such-page";e("search").dispatchEvent(new Event("input"));
  check(!e("empty-pages").hidden&&e("rows").rows.length===0,"empty filter");
  e("reset-filters").click();check(e("empty-pages").hidden&&e("rows").rows.length===6,"restore all");
  view("shared").click();check(!e("shared-section").hidden,"shared tab");
  view("signals").click();check(e("shared-section").hidden&&!e("signals-section").hidden,"signals tab");
  view("explore").click();check(!e("explore-view").hidden&&e("signals-section").hidden,"return");
  check(document.documentElement.scrollWidth<=innerWidth+2,"no overflow after navigation");
  result.textContent="PASS";
 }catch(error){result.textContent="FAIL: "+error.message;}
 document.body.append(result);
})();
"""
        document = document.replace("'; style-src", "' 'sha256-" + _hash(script) + "'; style-src", 1)
        document = document.replace("</body>", "<script>" + script + "</script></body>", 1)
        for size in ("1440,900", "1000,720", "390,844"):
            with self.subTest(window_size=size):
                output = self.dump_dom(document, window_size=size)
                self.assertIn('<p id="workspace-test">PASS</p>', output[-3000:])
