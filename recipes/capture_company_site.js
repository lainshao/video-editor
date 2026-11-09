// Capture a real company webpage as a vertical scroll video for compose_company_site.py.
// Usage: node capture_company_site.js https://example.com/ site.mp4 [seconds=5] [scroll_px=900]
const fs = require('fs');
const path = require('path');
const os = require('os');
const cp = require('child_process');

function loadPuppeteer() {
  for (const name of ['puppeteer-core', 'puppeteer']) {
    try { return require(name); } catch (_) {}
  }
  const base = path.join(os.homedir(), '.npm', '_npx');
  if (fs.existsSync(base)) for (const dir of fs.readdirSync(base)) {
    for (const name of ['puppeteer-core', 'puppeteer']) {
      try { return require(path.join(base, dir, 'node_modules', name)); } catch (_) {}
    }
  }
  throw new Error('puppeteer-core is unavailable');
}

const [url, outArg, secondsArg='5', scrollArg='900'] = process.argv.slice(2);
if (!url || !outArg || !/^https?:\/\//i.test(url)) {
  console.error('Usage: node capture_company_site.js https://company.com/ site.mp4 [seconds=5] [scroll_px=900]');
  process.exit(2);
}
const seconds=Number(secondsArg), scrollPx=Number(scrollArg), fps=30;
if (!(seconds>0 && seconds<=30 && scrollPx>=0)) throw new Error('seconds must be 0–30 and scroll_px >= 0');
const out=path.resolve(outArg);
fs.mkdirSync(path.dirname(out),{recursive:true});
const frameDir=fs.mkdtempSync(out.replace(/\.[^.]+$/, '')+'.frames-');

(async()=>{
  const puppeteer=loadPuppeteer();
  const browser=await puppeteer.launch({executablePath:process.env.CHROME_BIN||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:'new',args:['--no-sandbox','--hide-scrollbars']});
  try {
    const page=await browser.newPage();
    await page.setViewport({width:1080,height:1920,deviceScaleFactor:1});
    await page.goto(url,{waitUntil:'domcontentloaded',timeout:60000});
    await new Promise(r=>setTimeout(r,3000));
    const frames=Math.ceil(seconds*fps);
    for(let i=0;i<frames;i++){
      const u=frames===1?0:i/(frames-1), eased=u*u*(3-2*u);
      await page.evaluate(y=>window.scrollTo(0,y),scrollPx*eased);
      await page.screenshot({path:path.join(frameDir,`f${String(i).padStart(4,'0')}.jpg`),type:'jpeg',quality:90});
    }
    fs.writeFileSync(out+'.source.json',JSON.stringify({url,captured_at:new Date().toISOString(),seconds,scroll_px:scrollPx,viewport:'1080x1920'},null,2));
  } finally { await browser.close(); }
  const p=cp.spawnSync('ffmpeg',['-hide_banner','-loglevel','error','-y','-framerate',String(fps),'-i',path.join(frameDir,'f%04d.jpg'),'-c:v','libx264','-crf','20','-pix_fmt','yuv420p',out],{stdio:'inherit'});
  if(p.status!==0) process.exit(p.status||1);
  console.log(out);
})().catch(e=>{console.error(e);process.exit(1)});
