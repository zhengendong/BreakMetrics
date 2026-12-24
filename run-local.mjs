import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
const python=process.env.BM_PYTHON || (process.platform==='win32' ? (existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'python') : (existsSync('.venv/bin/python')?'.venv/bin/python':'python3'));
const template=process.env.BREAKMETRICS_SEGMENTATION_TEMPLATE||'runtime/templates/v0.2.1/manifest.json';
if(existsSync(template))console.log(`[OK] Segmentation template ${template}`);
else console.warn(`[WARN] Segmentation template not found: ${template}\n`+
  '       Auto phase segmentation will show "not configured"; the workbench\n'+
  '       still starts for manual review. Unzip the private template package\n'+
  `       so manifest.json sits at ${template} (never commit runtime/).`);
const at=process.argv.indexOf('--port');
const port=at>=0?process.argv[at+1]:process.env.PORT || '8765';
const child=spawn(python,['-m','backend.server','--port',port,'--preview-port','4173'],{stdio:'inherit'});
child.on('error',e=>{console.error(e);process.exitCode=1;});
child.on('exit',code=>{process.exitCode=code??0;});
for(const sig of ['SIGINT','SIGTERM'])process.on(sig,()=>child.kill(sig));
