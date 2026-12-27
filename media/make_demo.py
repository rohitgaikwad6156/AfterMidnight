"""Render a narrated, evidence-backed AfterMidnight demo (local files only).

No network calls. No production account data. Input screen captures must have
passed a human privacy review; the code won't generate imitation dashboards.
The only rendered visualizations other than captured product screens are
explicitly labelled explanatory graphics and measured benchmark summary.
"""
import argparse, hashlib, json, math, os, shutil, subprocess, sys, wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
import numpy as np

W,H,FPS = 1920,1080,24
BG, PANEL, LINE, TEXT, MUTED, GOLD, MINT, PINK = (
    "#10191E", "#18272E", "#34464E", "#EFF4EE", "#ABBAB9", "#FECF6E", "#62DEC2", "#FB9B98")
FONTDIR=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"

def font(px, weight="normal"):
    choices={"normal":("segoeui.ttf","DejaVuSans.ttf"),"bold":("segoeuib.ttf","DejaVuSans-Bold.ttf"),
             "mono":("consola.ttf","DejaVuSansMono.ttf")}
    for v in choices[weight]:
        for n in (str(FONTDIR/v),v):
            try: return ImageFont.truetype(n,px)
            except OSError: pass
    raise RuntimeError("A licensed local sans font and monospaced font are required.")

def clipped_text(d, point, text, size, fill=TEXT, weight="normal", max_width=None):
    f=font(size,weight)
    while max_width and d.textlength(text,font=f)>max_width and size>14:
        size-=1; f=font(size,weight)
    d.text(point,text,font=f,fill=fill)

def wrap(d,s,px,maxw,weight="normal"):
    f=font(px,weight); lines=[]
    for w in s.split():
        if lines and d.textlength(lines[-1]+" "+w,font=f)<=maxw: lines[-1]+=" "+w
        else: lines.append(w)
    return lines

def common(d,i,n,section,kind):
    d.rounded_rectangle((70,48,112,90),10,fill=GOLD)
    d.line((79,78,89,62,98,78,105,66),fill=BG,width=3)
    clipped_text(d,(128,44),"AFTER",29,TEXT,"bold")
    clipped_text(d,(222,44),"MIDNIGHT",29,MINT,"bold")
    clipped_text(d,(400,51),"FIELD NOTES   /   AGENT TRACING",22,MUTED,"mono")
    clipped_text(d,(1220,52),kind.upper(),21,MUTED,"mono",575)
    d.line((70,104,1850,104), fill=LINE,width=2)
    clipped_text(d,(73,124),f"{i:02d} / {n:02d}     {section.upper()}",23,GOLD,"mono",1370)

def shot_base(scene,i,n,root):
    im=Image.new("RGB",(W,H),BG); d=ImageDraw.Draw(im)
    typ=scene["type"]; common(d,i,n,scene["section"],scene["type_label"])
    clipped_text(d,(70,168),scene["heading"],57,weight="bold",max_width=1770)
    if typ=="screen":
        screen=(root/scene["source"]).resolve()
        if not screen.is_file() or not scene.get("reviewed_for_privacy"):
            raise ValueError("Missing privacy-reviewed evidence for "+scene["section"])
        with Image.open(screen) as f: cap=f.convert("RGB")
        if "crop" in scene:
            box=tuple(scene["crop"])
            if len(box)!=4 or min(box)<0 or box[2]>cap.width or box[3]>cap.height or box[2]<=box[0] or box[3]<=box[1]: raise ValueError("Invalid pixel crop")
            cap=cap.crop(box)
        # Original pixels, fitted without distortion/cropping. Any zooms are
        # via an explicit caller-supplied crop on a declared original screenshot.
        box=(72,257,1848,855); d.rounded_rectangle(box,16,fill=PANEL,outline=LINE,width=2)
        cap=ImageOps.contain(cap,(box[2]-box[0]-20,box[3]-box[1]-16),Image.Resampling.LANCZOS)
        im.paste(cap,(int((W-cap.width)/2),int((box[1]+box[3]-cap.height)/2)))
        clipped_text(d,(74,864),scene["evidence_caption"],23,MINT,max_width=1765)
    elif typ in ("title","clock"):
        title=typ=="title"
        d.rounded_rectangle((72,265,1848,855),24,fill=PANEL,outline=LINE,width=2)
        if title:
            clipped_text(d,(116,317),"A RIDER'S QUESTION",26,MINT,"mono")
            for j,s in enumerate(wrap(d,scene["question"],52,850,"bold")[:5]):
                clipped_text(d,(115,389+73*j),s,52,TEXT,"bold")
            d.line((1016,326,1016,793),fill=LINE,width=2)
            clipped_text(d,(1110,344),"WALL CLOCK",27,MUTED,"mono")
            clipped_text(d,(1090,417),scene["clock"],128,GOLD,"mono",672)
            clipped_text(d,(1110,650),scene["day"],31,TEXT,"mono",640)
            clipped_text(d,(1110,710),"Synthetic campus timetable",25,MUTED)
        else:
            cards=scene['cards']
            for j,card in enumerate(cards):
                x=119+j*840
                clipped_text(d,(x,320),card['label'],27,MINT if j else GOLD,'mono',725)
                clipped_text(d,(x,403),card['clock'],106,TEXT,'mono',690)
                clipped_text(d,(x,578),card['date'],37,TEXT,'bold',710)
                for k,s in enumerate(wrap(d,card['note'],30,708)[:2]):
                    clipped_text(d,(x,668+k*45),s,30,MUTED)
            d.line((929,330,929,790),fill=LINE,width=2)
    elif typ=="numbers":
        cols=scene["columns"]
        if len(cols)!=3:raise ValueError("Three measurement tiles required")
        for j,col in enumerate(cols):
            x=72+j*600; d.rounded_rectangle((x,273,x+570,819),20,fill=PANEL,outline=LINE,width=2)
            clipped_text(d,(x+32,314),col['label'].upper(),24,MUTED,'mono',505)
            clipped_text(d,(x+30,405),col['value'],75,GOLD if j==0 else MINT,'bold',515)
            for k,s in enumerate(wrap(d,col['note'],31,502)[:4]):
                clipped_text(d,(x+32,555+k*46),s,31,TEXT)
        clipped_text(d,(75,855),scene['evidence_caption'],23,MINT,max_width=1765)
    elif typ=="end":
        d.rounded_rectangle((72,267,1848,838),22,fill=PANEL,outline=LINE,width=2)
        clipped_text(d,(118,319),"REPRODUCE THE INVESTIGATION",29,MINT,'mono')
        for j,s in enumerate(scene['lines'][:4]):
            clipped_text(d,(120,405+j*89),s,40,TEXT,'bold',1620)
    else: raise ValueError('Unrecognized scene type: '+typ)
    return im

def stamp(t):
    ms=round(t*1000); return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"

def hashfile(path):
    with open(path,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("manifest",type=Path); ap.add_argument("--voice-model",type=Path,required=True)
    ap.add_argument("--work",type=Path,required=True); ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--preview-test",action="store_true",help="Local technical test only; cannot produce a final file.")
    a=ap.parse_args(); seq=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    out=a.output.resolve(); work=a.work.resolve(); work.mkdir(parents=True,exist_ok=True)
    if not a.preview_test and not seq.get('evidence_verified'):raise ValueError("Only verified evidence may be rendered")
    if a.preview_test and 'TEST' not in out.name:raise ValueError('Test output must name itself TEST')
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise SystemExit("FFmpeg/FFprobe required")
    from piper_tts import PiperVoice,SynthesisConfig
    voice=PiperVoice.load(str(a.voice_model)); sc=SynthesisConfig(length_scale=1.06,noise_scale=.45,noise_w_scale=.60,sentence_silence=.10)
    root=a.manifest.resolve().parent
    expected_types={"title","screen","clock","numbers","end"}
    if not a.preview_test:
        if {s['type'] for s in seq['scenes']}!=expected_types:raise ValueError("Incomplete feature/evidence set")
        if sum(s.get("evidence_source")=="Sentry capture" for s in seq["scenes"])<2:
            raise ValueError("Two genuine Sentry captures are required for a final video")
    if any('TODO' in x or '{{' in x for s in seq['scenes'] for x in s['speech']):raise ValueError('Unresolved narration')
    records=[]; scene_starts=[]; pcm=[]; nframe=0; srt=[]; sr=22050
    for i,s in enumerate(seq['scenes'],1):
        scene_starts.append(nframe); base=shot_base(s,i,len(seq['scenes']),root)
        for j,line in enumerate(s['speech'],1):
            clip=work/f'vo_{i:02d}_{j:02d}.wav'
            with wave.open(str(clip),'wb') as f: voice.synthesize_wav(line,f,syn_config=sc)
            with wave.open(str(clip),'rb') as f:
                if f.getframerate()!=sr or f.getsampwidth()!=2 or f.getnchannels()!=1:raise ValueError('Unexpected narration PCM format')
                audio=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
            # Leave a natural breath without clipping any spoken sample.
            head=0.16 if j==1 else .04; tail=.34 if j==len(s['speech']) else .12
            durframes=math.ceil((head+len(audio)/sr+tail)*FPS)
            left=round(sr*(nframe/FPS)); right=round(sr*((nframe+durframes)/FPS))
            arr=np.zeros(right-left,dtype='<i2'); off=round(sr*head); arr[off:off+len(audio)]=audio;pcm.append(arr)
            start=nframe/FPS; finish=(nframe+durframes)/FPS; caption=s.get('captions',s['speech'])[j-1]
            srt.append(f"{len(srt)+1}\n{stamp(start)} --> {stamp(finish-.001)}\n{caption}\n")
            img=base.copy(); d=ImageDraw.Draw(img); d.line((72,906,1848,906),fill=LINE,width=2)
            for k,t in enumerate(wrap(d,caption,34,1710)[:2]):clipped_text(d,(72,924+k*47),t,34,TEXT)
            d.line((72,1042,1848,1042),fill=LINE,width=5)
            jpos=((i-1)+j/len(s['speech']))/len(seq['scenes'])
            d.line((72,1042,72+1776*jpos,1042),fill=MINT,width=5)
            image_file=work/f'frame_{i:02d}_{j:02d}.png';img.save(image_file,optimize=False)
            records.append((image_file,durframes)); nframe+=durframes
    dur=nframe/FPS
    if not a.preview_test and not (60<=dur<=120):raise ValueError(f"Outside requested 60-120 s: {dur:.2f}")
    master=work/'voice.wav'
    with wave.open(str(master),'wb') as f:f.setparams((1,2,sr,0,'NONE','not compressed')); f.writeframes(np.concatenate(pcm).tobytes())
    allshots=work/'frames.ffconcat'
    listing=['ffconcat version 1.0']
    for f,n in records: listing.extend([f"file '{f.name}'",f"option framerate {FPS}",f"duration {n/FPS:.9f}"])
    listing.extend([f"file '{records[-1][0].name}'",f"option framerate {FPS}"])
    allshots.write_text('\n'.join(listing)+'\n',encoding='utf8')
    out.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-y','-f','concat','-safe','0','-i',str(allshots),'-i',str(master),'-map','0:v:0','-map','1:a:0','-vf',f'fps={FPS},format=yuv420p','-af','highpass=f=62,loudnorm=I=-16:TP=-1.6:LRA=7,aresample=48000','-c:v','libx264','-threads','4','-preset','medium','-crf','18','-c:a','aac','-b:a','160k','-r',str(FPS),'-t',f'{dur:.8f}','-movflags','+faststart',str(out)],check=True)
    (out.with_suffix('.srt')).write_text('\n'.join(srt),encoding='utf-8')
    # Measure the decoded final AAC, not the pre-encoding WAV.
    import re
    loud=subprocess.run(['ffmpeg','-nostdin','-hide_banner','-i',str(out),'-vn','-af','ebur128=peak=true','-f','null','-'],capture_output=True,text=True,check=True).stderr
    summaries=loud.split("Summary:")
    summary=summaries[-1]
    integ=re.search(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS",summary)
    peak=re.search(r"\bPeak:\s*(-?\d+(?:\.\d+)?)\s*dBFS",summary)
    if not (integ and peak):raise ValueError("Final audio measurement missing.")
    audio_qa=dict(integrated_lufs=float(integ.group(1)),true_peak_dbfs=float(peak.group(1)))
    if audio_qa['true_peak_dbfs']>=-.1:raise ValueError("Audio decoded too close to clipping.")
    if not a.preview_test and not -19<=audio_qa['integrated_lufs']<=-13:raise ValueError("Unexpected spoken loudness.")
    proof=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration,size:stream=codec_name,width,height,r_frame_rate,nb_frames,channels,sample_rate','-of','json',str(out)]))
    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(out),'-f','null','-'],check=True)
    if abs(float(proof['format']['duration'])-dur)>.08:raise ValueError('Export duration mismatch')
    qa=dict(seconds=dur,frames=nframe,model_sha256=hashfile(a.voice_model),mp4_sha256=hashfile(out),
            pictures=[{'section':s['section'],'start_sec':scene_starts[k]/FPS,'source_kind':s['type_label'],
                        **({'image_sha256':hashfile(root/s['source'])} if 'source' in s else {})}
                      for k,s in enumerate(seq['scenes'])],ffprobe=proof,audio_qa=audio_qa,full_decode=True,generated_voice='Piper en_US-ljspeech-high',music=False)
    out.with_suffix('.qa.json').write_text(json.dumps(qa,indent=2),encoding='utf8')
    print(json.dumps(qa,indent=2))

if __name__=='__main__':main()