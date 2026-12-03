"""Exercise the compiled HTML, real SQLite WASM and local file loading in Chromium."""

import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph, write_snapshot


def main() -> None:
    document = Path(sys.argv[1]).read_text(encoding="utf-8")
    screenshot_directory = Path(sys.argv[2])
    browser = shutil.which("google-chrome") or shutil.which("chromium")
    if not browser:
        raise RuntimeError("Chromium is required")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        create_demo(root / "demo")
        graph = (root / "demo/graph.json").read_bytes()
        database = (root / "demo/analytics.sqlite").read_bytes()
        replacement = root / "replacement.json"
        write_snapshot(replacement, build_graph("https://example.com/", "second",
            [Page("https://example.com/", 200, title="Replacement"), Page("https://example.com/new", 200)],
            [("https://example.com/", "https://example.com/new")]))
        payload = json.dumps([base64.b64encode(x).decode("ascii") for x in
                              (graph, database, replacement.read_bytes())])
        script = """
(async()=>{
 const $t=id=>document.getElementById(id);
 const check=(v,m)=>{if(!v)throw Error(m);};
 const result=document.createElement("p");result.id="portable-test";
 const wait=()=>new Promise(r=>setTimeout(r,25));
 const bytes=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0));
 const payload=__PAYLOAD__;
 async function upload(id,b,name){
  const dt=new DataTransfer();dt.items.add(new File([b],name));
  const el=$t(id);el.files=dt.files;el.dispatchEvent(new Event("change"));
  for(let i=0;i<200&&el.disabled;i++)await wait();
  check(!el.disabled,"file load timeout");
  check($t("status").dataset.error!=="true",$t("status").textContent);
 }
 try{
  await upload("graph-file",bytes(payload[0]),"graph.json");
  check(!$t("workspace").hidden,"workspace visible");
  check($t("nodes").querySelectorAll("circle").length===6,"graph nodes");
  check($t("edges").querySelectorAll("path").length>0,"real edges");
  const selectedNode=$t("nodes").querySelector(".selected");
  check(selectedNode,"selected seed");
  const product=[...$t("nodes").querySelectorAll("circle")].find(n=>n.getAttribute("aria-label").endsWith("/products"));
  product.dispatchEvent(new PointerEvent("pointerenter",{clientX:500,clientY:300}));
  check(!$t("hover").hidden&&$t("hover").textContent.includes("Products"),"hover contents");
  product.dispatchEvent(new PointerEvent("pointerleave"));
  check($t("hover").hidden,"hover dismissed");
  product.dispatchEvent(new MouseEvent("click"));
  check($t("selected").textContent.includes("Products"),"graph selection");
  const before=$t("map").getAttribute("viewBox");$t("zoom-in").click();
  check($t("map").getAttribute("viewBox")!==before,"zoom");
  $t("fit").click();check($t("map").getAttribute("viewBox")===before,"reset zoom");
  await upload("db-file",bytes(payload[1]),"analytics.sqlite");
  check(!$t("date-controls").hidden,"SQLite enabled");
  document.querySelector('[data-tab="analytics"]').click();
  check($t("inspector").textContent.includes("example product"),"query rows loaded from actual SQLite");
  check($t("inspector").textContent.includes("350"),"total impressions");
  $t("start").value="2026-11-02";$t("apply").click();
  check($t("inspector").textContent.includes("200"),"date filter");
  $t("search").value="products";$t("search").dispatchEvent(new Event("input"));
  check($t("nodes").querySelectorAll("circle").length===1,"graph filter");
  $t("reset").click();check($t("nodes").querySelectorAll("circle").length===6,"reset");
  await upload("graph-file",bytes(payload[2]),"replacement.json");
  check($t("nodes").querySelectorAll("circle").length===2,"replace JSON");
  check($t("selected").textContent.includes("Replacement"),"replacement selection");
  check(!$t("date-controls").hidden,"retain SQLite on graph reload");
  $t("clear-db").click();check($t("date-controls").hidden,"detach SQLite");
  await upload("graph-file",bytes(payload[0]),"graph.json");
  await upload("db-file",bytes(payload[1]),"analytics.sqlite");
  const p=[...$t("nodes").querySelectorAll("circle")].find(n=>n.getAttribute("aria-label").endsWith("/products"));
  p.dispatchEvent(new MouseEvent("click"));
  check(document.documentElement.scrollWidth<=innerWidth+2,"horizontal overflow");
  result.textContent="PASS";
 }catch(e){result.textContent="FAIL: "+e.message;}
 document.body.append(result);
})()
""".replace("__PAYLOAD__", payload)
        sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        test_document = document.replace("'wasm-unsafe-eval';", f"'wasm-unsafe-eval' 'sha256-{sha}';", 1)
        test_document = test_document.replace("</body>", "<script>"+script+"</script></body>", 1)
        path = root / "test.html"
        path.write_text(test_document, encoding="utf-8", newline="\n")
        screenshot_directory.mkdir(parents=True, exist_ok=True)
        for size in ("1440,900", "1152,720", "390,844"):
            flags = [browser, "--headless", "--disable-background-networking", "--disable-component-update",
                     "--no-first-run", "--no-default-browser-check",
                     "--user-data-dir="+str(root/("profile-"+size)), "--window-size="+size,
                     "--virtual-time-budget=15000"]
            result = subprocess.run([*flags, "--dump-dom", path.as_uri()], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=50, check=True)
            if '<p id="portable-test">PASS</p>' not in result.stdout[-3000:]:
                raise RuntimeError("Portable viewer test failed: "+result.stdout[-3000:]+"\n"+result.stderr[-2000:])
            subprocess.run([*flags, "--screenshot="+str(screenshot_directory/("preview-"+size+".png")),
                            path.as_uri()], capture_output=True, timeout=50, check=True)
            print("Portable viewer: real JSON + SQLite + hover + replacement + date filters, viewport "+size)


if __name__ == "__main__":
    main()
