import os
import csv
import json
import asyncio
from pathlib import Path
from pydantic import BaseModel, Field
from openai import AsyncOpenAI
from extract_stihl_catalog import split_pages

class ProductData(BaseModel):
    descripcion_corregida: str = Field(description="La descripción corregida y con buena gramática y sentido. Evitar viñetas y datos que vayan en las características. Si no hay descripción, devuelve string vacío.")
    caracteristicas: list[str] = Field(description="Lista de características técnicas del producto encontradas en tablas, ej: ['Peso: 2,0 kg']. Si no hay, devuelve lista vacía.")

async def process_product(client: AsyncOpenAI, row: dict, page_text: str, sem: asyncio.Semaphore):
    async with sem:
        if not row['Nombre']:
            return row
            
        prompt = f"""
        Eres un asistente experto en procesar catálogos para una tienda online.
        Se te proporciona el texto de una página de catálogo y tienes que extraer y corregir los datos de un producto específico.
        
        PRODUCTO A EXTRAER: {row['Nombre']} (SKU: {row['SKU']})
        TEXTO DE REFERENCIA EXTRAÍDO INICIALMENTE: {row.get('Descripción extraída', '')}
        
        TAREAS:
        1. Busca en el texto la descripción que le corresponda, corrigiendo mayúsculas, signos de puntuación, erratas del OCR, y dándole un sentido fluido y gramaticalmente perfecto. NO inventes cosas. Si no hay descripción, devuelve "".
        2. Extrae las características técnicas (peso, medidas, potencia, etc.) que estén en formato tabla para ESTE producto en específico, devolviéndolas como una lista. Formato: "Característica: Valor Unidad".

        TEXTO DE LA PÁGINA:
        {page_text[:4000]}
        """
        
        try:
            completion = await client.beta.chat.completions.parse(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "Eres un asistente de e-commerce experto."},
                    {"role": "user", "content": prompt}
                ],
                response_format=ProductData,
                temperature=0.1
            )
            
            result = completion.choices[0].message.parsed
            
            # Update the row
            row['Descripción extraída'] = result.descripcion_corregida
            row['Características'] = "\n".join(f"- {c}" for c in result.caracteristicas)
            row['Estado_IA'] = "OK"
            
        except Exception as e:
            row['Características'] = ""
            row['Estado_IA'] = f"Error: {str(e)}"
            
        return row

async def run_enrichment(api_key: str, job_dir: Path, progress_callback=None):
    client = AsyncOpenAI(api_key=api_key)
    sem = asyncio.Semaphore(15) # Concurrent limits
    
    text_path = job_dir / "catalogo.txt"
    input_csv = job_dir / "productos_revision.csv"
    output_csv = job_dir / "productos_enriquecidos.csv"
    
    # Read the text for pages
    try:
        text = text_path.read_text(encoding='utf-8', errors='replace')
        pages = ["\n".join(p) for p in split_pages(text)]
    except Exception as e:
        if progress_callback:
            progress_callback(0, 0, f"Error leyendo PDF text: {str(e)}")
        return False
        
    if not input_csv.exists():
        if progress_callback: progress_callback(0, 0, "No se encuentra el CSV base. Procesa el PDF primero.")
        return False
        
    rows = []
    with open(input_csv, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter=';')
        for r in reader:
            rows.append(r)
            
    total = len(rows)
    tasks = []
    
    for i, r in enumerate(rows):
        page_idx = -1
        if 'Página' in r:
            try:
                page_idx = int(r['Página']) - 1
            except:
                pass
                
        page_text = pages[page_idx] if 0 <= page_idx < len(pages) else ""
        r['_index'] = i
        tasks.append(process_product(client, r, page_text, sem))
    
    completed = 0
    enriched_rows = []
    
    # Execute with progress
    for coro in asyncio.as_completed(tasks):
        res = await coro
        enriched_rows.append(res)
        completed += 1
        if progress_callback:
            progress_callback(completed, total, "Procesando...")
            
    # Sort back to original order by _index
    enriched_rows.sort(key=lambda x: x.get('_index', 999999))
    for r in enriched_rows:
        if '_index' in r:
            del r['_index']
    
    # Save enriched CSV
    if enriched_rows:
        fieldnames = list(enriched_rows[0].keys())
        if 'Características' not in fieldnames:
            fieldnames.append('Características')
        if 'Estado_IA' not in fieldnames:
            fieldnames.append('Estado_IA')
            
        with open(output_csv, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=';')
            writer.writeheader()
            writer.writerows(enriched_rows)
            
        if progress_callback: progress_callback(total, total, "¡Completado!")
        return True
    return False

def start_enrichment_sync(api_key: str, job_dir: Path, progress_callback=None):
    asyncio.run(run_enrichment(api_key, job_dir, progress_callback))
