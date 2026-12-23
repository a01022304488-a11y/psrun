var doc=app.activeDocument; var o=[]; for(var i=0;i<doc.layers.length;i++) o.push(i+':'+doc.layers[i].name); o.join(' ;; ');
