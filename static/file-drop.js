'use strict';

// Browsers can expose a dragged thumbnail as a file. Mark the drag itself so
// cancelling it cannot affect the next drop, and dragging out still works.
const galleryDrag = 'application/x-stylediscovery-image';
window.ondragstart = e=> {
  if (e.target.tagName === 'IMG') e.dataTransfer.setData(galleryDrag,'1');
};
function acceptsFileDrop({types}) {
  return types.includes('Files') && !types.includes(galleryDrag) && !topDialog();
}
window.ondragover = e=> {
  e.preventDefault();
  const drag = $('drag');
  if (!acceptsFileDrop(e.dataTransfer)) {
    drag.hidden = true;
    if (e.dataTransfer.types.includes(galleryDrag)) e.dataTransfer.dropEffect = 'none';
  } else if (drag.hidden) {
    drag.textContent = onCharacters()?'松开以导入角色':'松开以导入画风';
    drag.hidden = false;
  }
};
window.ondragleave = e=> { if (!e.relatedTarget) $('drag').hidden=true; };
window.ondrop = e=> {
  e.preventDefault();
  $('drag').hidden = true;
  const transfer = e.dataTransfer;
  if (acceptsFileDrop(transfer) && transfer.files.length) importFiles(transfer.files,onCharacters());
};
