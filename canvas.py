"""Build an editable ComfyUI 0.4 LiteGraph document from a saved API snapshot."""
from uuid import uuid4
from preferences import LORA_FIELDS, lora_nodes

# Socket order must match the frontend. Widget values are serialized separately.
LAYOUT = {
    "1": (0, 40, 340, 100, "MODEL", "unet_name weight_dtype"),
    "2": (0, 250, 340, 130, "CLIP", "clip_name type device"),
    "3": (0, 490, 340, 90, "VAE", "vae_name"),
    "5": (930, 340, 360, 220, "CONDITIONING", "text"),
    "6": (930, 630, 360, 190, "CONDITIONING", "text"),
    "7": (930, 890, 360, 120, "LATENT", "width height batch_size"),
    "8": (410, 40, 430, 950, "MODEL", ""),
    "12": (930, 40, 360, 110, "MODEL", "lora_name strength_model"),
    "13": (1370, 40, 330, 160, "MODEL", "double_layers single_layers start_percent end_percent"),
    "14": (1790, 40, 430, 110, "FLUX2_PID", "pid_name precision"),
    "9": (1370, 360, 330, 460, "LATENT", "seed steps cfg sampler_name scheduler denoise"),
    "10": (1790, 360, 240, 90, "IMAGE", ""),
    "11": (1790, 550, 430, 480, None, ""),
}


def snap_values(kind, data):
    def pair(i):
        key = "weight_" if kind == "SnapRefMoss" else "strength_"
        return [data.get("reference_"+str(i), "none"), data.get(key+str(i), 1.0)]
    if kind == "SnapRefMoss":
        values = [data["adapter"], data["reference_1"], data["strength"], data["fidelity"],
                  data.get("weight_1", 1.0)]
        for i in range(2, 5):
            values.extend(pair(i))
        values.extend([data["mode"], data.get("style_share", -1), data.get("mix_roles","")])
        for i in range(5, 9):
            values.extend(pair(i))
        values.extend([data.get("multi_character",False), data.get("character_strength",1), data.get("style_strength",1)])
    else:
        values = [data[key] for key in ("adapter","reference","mode","strength","fidelity")]
        for i in range(2, 9):
            values.extend(pair(i))
        values.extend([data.get("mix_roles",""), data.get("two_characters",False)])
    return values + ["image",""]


def canvas(graph):
    nodes, links = {}, []
    stack = {key: i for i, (key, _) in enumerate(lora_nodes(graph))}
    for order, (key, node) in enumerate(graph.items()):
        kind, data = node["class_type"], node["inputs"]
        if key in stack:
            x, y, width, height = 395, 40 + stack[key] * 190, 350, 156
            output, widget_keys = "MODEL CLIP", " ".join(LORA_FIELDS)
        else:
            x, y, width, height, output, widget_keys = LAYOUT[key]
            if stack and x >= 410:
                x += 410
        values = [data[name] for name in widget_keys.split()]
        if key == "8":
            values = snap_values(kind, data)
        if key == "9":
            values.insert(1, "fixed")
        nodes[key] = dict(id=int(key), type=kind, pos=[x,y], size=[width,height], flags={},
                          mode=0, order=order, properties={"Node name for S&R":kind},
                          inputs=[], widgets_values=values,
                          outputs=[dict(name=kind_out,type=kind_out,slot_index=i,links=[])
                                   for i, kind_out in enumerate((output or "").split())])
        if key in ("5","6"):
            nodes[key]["title"] = "Positive" if key=="5" else "Negative"
    for key, node in graph.items():
        sockets = nodes[key]["inputs"]
        for name, value in node["inputs"].items():
            if not isinstance(value,list):
                continue
            source, slot = value
            output = nodes[source]["outputs"][slot]
            lid = len(links)+1
            links.append([lid,int(source),slot,int(key),len(sockets),output["type"]])
            sockets.append(dict(name=name, type=output["type"],link=lid))
            output["links"].append(lid)
    return dict(id=str(uuid4()), revision=0, version=0.4, last_node_id=max(map(int,nodes)),
                last_link_id=len(links), nodes=list(nodes.values()), links=links, groups=[],
                config={}, extra=dict(ds=dict(scale=.55, offset=[60,55])))
