var doc=app.activeDocument;
var out=[];
var L=null;
for(var i=0;i<doc.artLayers.length;i++) if(doc.artLayers[i].name=='00B_纯白背景'){L=doc.artLayers[i];break;}
out.push('L='+(L?L.name+' bounds='+L.bounds:'null'));
if(L){
  out.push('doc.layers len='+doc.layers.length+' last='+doc.layers[doc.layers.length-1].name+' type='+doc.layers[doc.layers.length-1].typename);
  try{
    var tgt=doc.layers[doc.layers.length-1];
    L.move(tgt, ElementPlacement.PLACEAFTER);
    out.push('move AFTER bottom OK');
  }catch(e){ out.push('move ERR: '+e.message); }
  try{
    L.move(doc, ElementPlacement.PLACEATEND);
    out.push('move PLACEATEND OK; now last='+doc.layers[doc.layers.length-1].name);
  }catch(e2){ out.push('PLACEATEND ERR: '+e2.message); }
}
out.join(' ;; ');
