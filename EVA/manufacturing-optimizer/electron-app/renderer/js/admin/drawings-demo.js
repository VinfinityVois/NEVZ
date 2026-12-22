/* Local-only drawing preview. Files are not uploaded to the backend or stored. */
const picker=document.getElementById('nevzDrawingUpload');
const target=document.getElementById('nevzUploadedDrawings');
if(picker&&target){
  picker.addEventListener('change',()=>{
    target.replaceChildren();
    const files=Array.from(picker.files||[]);
    if(!files.length){target.innerHTML='<div class="nevz-empty-upload">Файлы не выбраны.</div>';return;}
    files.forEach(file=>{
      const card=document.createElement('article');card.className='nevz-uploaded-item';
      const caption=document.createElement('div');caption.textContent=file.name+' · '+Math.max(1,Math.round(file.size/1024))+' КБ';
      if(file.type.startsWith('image/')){
        const img=document.createElement('img');img.alt='Предпросмотр '+file.name;
        const url=URL.createObjectURL(file);img.src=url;img.addEventListener('load',()=>URL.revokeObjectURL(url),{once:true});
        card.append(img,caption);
      }else{
        const placeholder=document.createElement('div');placeholder.textContent='PDF добавлен в локальный список. Для просмотра PDF используйте штатный просмотрщик документа.';
        card.append(placeholder,caption);
      }
      target.append(card);
    });
  });
}
