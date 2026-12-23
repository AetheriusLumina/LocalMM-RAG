"""Auditable local embedding adapters; no remote code or silent evidence loss.

The Qwen wrapper below adapts the official Apache-2.0 embedding model wrapper:
QwenLM/Qwen3-VL-Embedding@393e2978d27852b0d0230d6994f37f9c15bed73c.
Changes: text/local verified images only, fail on preprocessing errors/overlength,
local checkpoint integrity checks, and explicit token/precision audit.
The upstream license is preserved in RET-20261013-004/research/QWEN_VL_LICENSE.
"""
import io
import hashlib
import json
from importlib import metadata
from pathlib import Path
import re
import time
from types import MethodType
from .indexing import sha256_file
from .evidence import checked_asset_bytes

DEFAULT_INSTRUCTION="Represent the user's input."
MAX_IMAGE_PIXELS=1800*32*32


def linear_patch_projection(conv,patches):
    """Exact algebra for one full, unpadded kernel per independent image patch.

    This avoids the unusually slow native BF16 Conv3D observed on this Windows
    GPU. We preserve weight order, bias, dtype and all patch pixels. Different
    floating-point reduction kernels can still introduce rounding differences;
    native/linear vector equivalence must be checked before benchmark use.
    """
    import torch.nn.functional as functional
    width=conv.weight[0].numel()
    if (conv.groups!=1 or tuple(conv.stride)!=tuple(conv.kernel_size) or tuple(conv.padding)!=(0,0,0)
        or tuple(conv.dilation)!=(1,1,1) or patches.ndim!=2 or patches.shape[1]!=width):
        raise ValueError('Linear projection requires independent, full nonoverlapping Conv3D patches')
    return functional.linear(patches.to(dtype=conv.weight.dtype),conv.weight.flatten(1),conv.bias)


def _linear_patch_forward(module,hidden):
    return linear_patch_projection(module.proj,hidden)


def channels_last_patch_projection(conv,patches):
    """Same Conv3D and BF16 values; only use CUDA-friendly tensor strides."""
    import torch
    pixels=patches.reshape(-1,conv.in_channels,*conv.kernel_size).to(dtype=conv.weight.dtype)
    pixels=pixels.contiguous(memory_format=torch.channels_last_3d)
    return conv(pixels).reshape(-1,conv.out_channels)


def _channels_last_patch_forward(module,hidden):
    return channels_last_patch_projection(module.proj,hidden)


def embedding_signature(corpus_sha256,identity,protocol,ids,code_sha256):
    """Resume only vectors made from the same inputs, protocol and implementation."""
    model={k:identity.get(k) for k in ('repo_id','revision','verified_weights','runtime_files','model','digest')}
    value={'corpus_sha256':corpus_sha256,'model':model,'protocol':protocol,'ids':list(ids),'code_sha256':code_sha256}
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()


def loading_info_json(value):
    """Transformers 5.x uses sets; preserve each key in stable JSON metadata."""
    if isinstance(value,dict):return {k:loading_info_json(v) for k,v in value.items()}
    if isinstance(value,set):return [loading_info_json(v) for v in sorted(value,key=repr)]
    if isinstance(value,(list,tuple)):return [loading_info_json(v) for v in value]
    return value


def validate_lengths(mask,max_length):
    import torch
    if mask.ndim!=2 or mask.shape[0]<1 or mask.shape[1]<1 or not torch.all((mask==0)|(mask==1)):
        raise ValueError('Invalid token attention mask')
    lengths=mask.sum(dim=1).int().tolist()
    if any(n<1 or n>max_length for n in lengths):
        raise ValueError('Input is empty or exceeds token budget; refusing truncation')
    return lengths


def pool_embedding(hidden,mask,mode):
    """Pool only valid tokens, then normalize in FP32 for stable cosine scores."""
    import torch
    if hidden.ndim!=3 or mask.shape!=hidden.shape[:2] or mode not in ('mean','last'):
        raise ValueError('Hidden states, attention mask or pooling mode differ')
    validate_lengths(mask,mask.shape[1])
    if not torch.isfinite(hidden).all():raise ValueError('Nonfinite model hidden state')
    hidden=hidden.float()
    if mode=='mean':
        pooled=hidden.masked_fill(~mask[...,None].bool(),0).sum(dim=1)/mask.sum(dim=1)[:,None]
    else:
        # Valid for both left and right padding; padding must never be pooled.
        last=mask.shape[1]-1-mask.flip(dims=[1]).argmax(dim=1)
        pooled=hidden[torch.arange(hidden.shape[0],device=hidden.device),last]
    norms=pooled.norm(dim=1,keepdim=True)
    if not torch.isfinite(norms).all() or (norms<=1e-8).any():
        raise ValueError('Embedding is nonfinite or has zero length')
    return pooled/norms


def format_text(kind,text,role):
    if kind not in ('nemotron','qwen_vl') or role not in ('query','document') or not isinstance(text,str) or not text.strip():
        raise ValueError('Invalid embedding kind, role or empty text')
    if kind=='nemotron':return ('query: ' if role=='query' else 'passage: ')+text
    return text


def verify_checkpoint(folder,repo_id,revision):
    """Bind actual checkpoint bytes to the fixed official download identity."""
    root=Path(folder).resolve()
    manifest=root/'LOCALMM_DOWNLOAD.json'
    if not manifest.is_file():raise ValueError('Checkpoint has no verified download manifest')
    record=json.loads(manifest.read_text(encoding='utf-8'))
    if record.get('repo_id')!=repo_id or record.get('revision')!=revision or not record.get('verified_weights'):
        raise ValueError('Checkpoint identity or verified weights differ')
    seen=set()
    for row in record['verified_weights']:
        path=(root/row['path']).resolve()
        if root not in path.parents or path in seen or path.suffix!='.safetensors':
            raise ValueError('Unsafe or duplicate checkpoint weight path')
        seen.add(path)
        if not isinstance(row.get('sha256'),str) or not re.fullmatch('[a-f0-9]{64}',row['sha256']):
            raise ValueError('Checkpoint weight lacks an official SHA256')
        if not path.is_file() or path.stat().st_size!=row['bytes'] or sha256_file(path)!=row['sha256']:
            raise ValueError('Checkpoint weight bytes changed or are missing')
    # Record every local non-code config/tokenizer/processor file the built-in
    # Transformers loaders may consume. This fingerprint is not a retroactive
    # assertion that Git/LFS authenticated these files; it binds their actual
    # bytes so a change cannot silently reuse old document embeddings.
    record['runtime_files']=[]
    for path in sorted(root.rglob('*')):
        relative=path.relative_to(root)
        if path.is_file() and '.cache' not in relative.parts and path.name!='LOCALMM_DOWNLOAD.json' and path.suffix in ('.json','.txt','.model','.jinja'):
            if root not in path.resolve().parents:raise ValueError('Runtime metadata escapes checkpoint directory')
            record['runtime_files'].append({'path':relative.as_posix(),'bytes':path.stat().st_size,'sha256':sha256_file(path)})
    return record


def _load_qwen_vl(folder):
    """Keep the official checkpoint's model.* key layout without an LM head."""
    import torch
    from transformers.models.qwen3_vl.modeling_qwen3_vl import Qwen3VLPreTrainedModel,Qwen3VLModel

    class Qwen3VLForEmbedding(Qwen3VLPreTrainedModel):
        _checkpoint_conversion_mapping={}
        accepts_loss_kwargs=False

        def __init__(self,config):
            super().__init__(config)
            self.model=Qwen3VLModel(config)
            self.post_init()

        def forward(self,**inputs):
            return self.model(**inputs,use_cache=False)

    return Qwen3VLForEmbedding.from_pretrained(str(folder),local_files_only=True,trust_remote_code=False,
        dtype=torch.bfloat16,attn_implementation='sdpa',output_loading_info=True)


class LocalEmbedder:
    def __init__(self,model_path,kind,repo_id,revision,max_length=8192,batch_size=2,device='cuda',max_pixels=MAX_IMAGE_PIXELS,vision_patch_mode='native_conv3d'):
        if kind not in ('nemotron','qwen_vl') or max_length<1 or batch_size<1 or device!='cuda' or max_pixels<4096 or vision_patch_mode not in ('native_conv3d','linear_exact','channels_last_conv3d'):
            raise ValueError('Invalid embedding model or runtime configuration')
        self.folder=Path(model_path)
        self.identity=verify_checkpoint(self.folder,repo_id,revision)
        self.kind,self.max_length,self.batch_size,self.device=kind,max_length,batch_size,device
        self.max_pixels=max_pixels
        self.vision_patch_mode=vision_patch_mode
        self.model=None
        self.protocol={'kind':kind,'max_length':max_length,'batch_size':batch_size,'device':device,
            'weight_dtype':'bfloat16','pooling_dtype':'float32','attention':'sdpa','truncate':False,'dimensions':2048,
            'pooling':'mean' if kind=='nemotron' else 'last','normalization':'L2',
            'query_prompt':'query: ' if kind=='nemotron' else DEFAULT_INSTRUCTION,
            'document_prompt':'passage: ' if kind=='nemotron' else DEFAULT_INSTRUCTION,
            'max_image_pixels':max_pixels if kind=='qwen_vl' else None}
        self.protocol['vision_patch_mode']=vision_patch_mode if kind=='qwen_vl' else None
        packages=['torch','transformers','tokenizers','numpy']
        if kind=='qwen_vl':packages+=['qwen-vl-utils','Pillow','torchvision']
        self.protocol['packages']={p:metadata.version(p) for p in packages}
        self.stats={}

    def load(self):
        if self.model is not None:return
        import torch
        from transformers import AutoTokenizer,AutoModel
        if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable; refusing a silent CPU experiment')
        if self.kind=='nemotron':
            self.tokenizer=AutoTokenizer.from_pretrained(self.folder,local_files_only=True,trust_remote_code=False,padding_side='left')
            self.model,info=AutoModel.from_pretrained(self.folder,local_files_only=True,trust_remote_code=False,
                dtype=torch.bfloat16,attn_implementation='sdpa',output_loading_info=True)
            if getattr(self.model.config,'is_causal',True):raise ValueError('Nemotron requires bidirectional attention')
        else:
            from transformers import Qwen3VLProcessor
            self.processor=Qwen3VLProcessor.from_pretrained(self.folder,local_files_only=True,trust_remote_code=False,padding_side='right')
            self.model,info=_load_qwen_vl(self.folder)
        if any(info.get(key) for key in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')):
            raise ValueError('Checkpoint architecture did not load exactly: '+json.dumps(info,default=str))
        self.model=self.model.to(self.device).eval()
        if self.kind=='qwen_vl' and self.vision_patch_mode=='linear_exact':
            # Only this project instance changes; never edit Transformers or
            # checkpoint files. Original module/weights remain registered.
            patch=self.model.model.visual.patch_embed
            patch.forward=MethodType(_linear_patch_forward,patch)
        if self.kind=='qwen_vl' and self.vision_patch_mode=='channels_last_conv3d':
            patch=self.model.model.visual.patch_embed
            patch.proj.to(memory_format=torch.channels_last_3d)
            patch.forward=MethodType(_channels_last_patch_forward,patch)
        self.loading_info=loading_info_json(info)

    def prepare(self,items,role):
        """No URL fetching, NULL substitutes, hidden clipping or OCR injection."""
        if self.kind=='nemotron':
            texts=[format_text(self.kind,item,role) for item in items]
            inputs=self.tokenizer(texts,padding=True,truncation=False,return_tensors='pt')
        else:
            from PIL import Image
            from qwen_vl_utils import process_vision_info
            conversations=[]
            for item in items:
                content=[]
                if isinstance(item,str):content.append({'type':'text','text':format_text(self.kind,item,role)})
                elif isinstance(item,dict) and item.get('image_path') and role=='document':
                    raw=checked_asset_bytes(Path(item['image_path']),item['image_sha256'])
                    picture=Image.open(io.BytesIO(raw)).convert('RGB')
                    content.append({'type':'image','image':picture,'min_pixels':4*32*32,'max_pixels':self.max_pixels})
                else:raise ValueError('Qwen embedding requires text or a verified local document image')
                conversations.append([{'role':'system','content':[{'type':'text','text':DEFAULT_INSTRUCTION}]},
                                      {'role':'user','content':content}])
            text=self.processor.apply_chat_template(conversations,add_generation_prompt=True,tokenize=False)
            # Propagate exceptions instead of embedding a synthetic NULL document.
            images,videos=process_vision_info(conversations,image_patch_size=16)
            if videos is not None:raise ValueError('Video is outside this document experiment')
            inputs=self.processor(text=text,images=images,truncation=False,padding=True,do_resize=False,return_tensors='pt')
        lengths=validate_lengths(inputs['attention_mask'],self.max_length)
        audit=[{'tokens':n,'truncated':False,'input_kind':'image' if isinstance(item,dict) else 'text'} for item,n in zip(items,lengths)]
        if 'image_grid_thw' in inputs:
            grids=iter(inputs['image_grid_thw'].tolist())
            for row in audit:
                if row['input_kind']=='image':row['image_grid_thw']=next(grids)
        return inputs,audit

    def encode(self,items,role='document'):
        import torch
        import numpy as np
        if not items or role not in ('query','document'):raise ValueError('Expected nonempty inputs and an explicit role')
        started=time.perf_counter();self.load()
        torch.cuda.reset_peak_memory_stats()
        batches=[];audit=[]
        for start in range(0,len(items),self.batch_size):
            inputs,rows=self.prepare(items[start:start+self.batch_size],role)
            inputs={k:v.to(self.device) for k,v in inputs.items()}
            with torch.inference_mode():
                outputs=self.model(**inputs,use_cache=False) if self.kind=='nemotron' else self.model(**inputs)
                vectors=pool_embedding(outputs.last_hidden_state,inputs['attention_mask'],self.protocol['pooling'])
            values=vectors.cpu().numpy()
            if values.shape!=(len(rows),2048) or not np.isfinite(values).all():raise ValueError('Invalid trained embedding output')
            batches.append(values);audit+=rows
        self.stats={'seconds':time.perf_counter()-started,'peak_allocated_bytes':torch.cuda.max_memory_allocated(),
            'peak_reserved_bytes':torch.cuda.max_memory_reserved(),'inputs':len(items),'max_tokens':max(r['tokens'] for r in audit)}
        return np.concatenate(batches),audit
