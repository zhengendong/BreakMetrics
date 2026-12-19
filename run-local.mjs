import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
const python=process.env.BM_PYTHON || (process.platform==='win32' ? (existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'python') : (existsSync('.venv/bin/python')?'.venv/bin/python':'python3'));
const at=process.argv.indexOf('--port');
const port=at>=0?process.argv[at+1]:process.env.PORT || '8765';
const child=spawn(python,['-m','backend.server','--port',port,'--preview-port','4173'],{stdio:'inherit'});
child.on('error',e=>{console.error(e);process.exitCode=1;});
child.on('exit',code=>{process.exitCode=code??0;});
for(const sig of ['SIGINT','SIGTERM'])process.on(sig,()=>child.kill(sig));
