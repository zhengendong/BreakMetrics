import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
const python=process.env.BM_PYTHON || (process.platform==='win32' ? (existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'python') : (existsSync('.venv/bin/python')?'.venv/bin/python':'python3'));
// Mirror backend/pipeline.py load_segmenter: a custom segmenter may run
// without any template; an explicitly configured template must exist;
// otherwise the default private template enables the built-in segmenter.
const segmenter=(process.env.BREAKMETRICS_SEGMENTER||'').trim();
const template=(process.env.BREAKMETRICS_SEGMENTATION_TEMPLATE||'').trim();
const defaultTemplate='runtime/templates/v0.2.1/manifest.json';
if(template&&existsSync(template))console.log(`[OK] Segmentation template ${template}`);
else if(template)console.warn(`[WARN] Segmentation template not found: ${template}\n`+
  '       Auto phase segmentation will show "not configured"; the workbench\n'+
  '       still starts for manual review. Check BREAKMETRICS_SEGMENTATION_TEMPLATE.');
else if(existsSync(defaultTemplate))console.log(`[OK] Segmentation template ${defaultTemplate}`);
else if(segmenter)console.log(`[OK] Custom segmenter ${segmenter} (no template configured)`);
else console.warn(`[WARN] Segmentation template not found: ${defaultTemplate}\n`+
  '       Auto phase segmentation will show "not configured"; the workbench\n'+
  '       still starts for manual review. Unzip the private template package\n'+
  `       so manifest.json sits at ${defaultTemplate} (never commit runtime/).`);
const at=process.argv.indexOf('--port');
const port=at>=0?process.argv[at+1]:process.env.PORT || '8765';
const child=spawn(python,['-m','backend.server','--port',port,'--preview-port','4173'],{stdio:'inherit'});
child.on('error',e=>{console.error(e);process.exitCode=1;});
child.on('exit',code=>{process.exitCode=code??0;});
for(const sig of ['SIGINT','SIGTERM'])process.on(sig,()=>child.kill(sig));
