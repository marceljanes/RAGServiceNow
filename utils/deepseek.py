import openai
import json

# DeepSeek API Key
DEEPSEEK_API_KEY = "sk-c9d9734606b54a1ab5ee8752f8b3c31c"

def improve_question_with_deepseek(question_data, pinecone_context):
    """Verbessert eine Quiz-Frage mit DeepSeek basierend auf Pinecone-Kontext"""
    try:
        # Pinecone Kontext formatieren
        context_text = "\n\n".join([
            f"Kategorie: {result.get('category', 'Unbekannt')}\nInhalt: {result.get('chunk_text', '')}"
            for result in pinecone_context if result.get('chunk_text')
        ])
        
        # Aktuelle Frage formatieren
        current_answers = "\n".join([
            f"{'✓' if ans.get('isCorrect') else '✗'} {ans.get('text', '')}"
            for ans in question_data.get('answers', [])
        ])
        
        prompt = f"""Du bist ein Experte für ServiceNow Quiz-Fragen. 

AUFGABE: Überarbeite die folgende Quiz-Frage basierend auf dem bereitgestellten Kontext. WICHTIG: Vergleiche die Frage und Antworten mit dem Kontext und korrigiere Fehler!

AKTUELLER KONTEXT AUS DOKUMENTATION:
{context_text}

AKTUELLE FRAGE:
Frage: {question_data.get('text', '')}

Antworten:
{current_answers}

Erklärung: {question_data.get('explanation', '')}

ANWEISUNGEN:
1. PRÜFE SORGFÄLTIG: Sind die markierten richtigen Antworten tatsächlich korrekt laut Kontext?
2. VERGLEICHE: Stimmt die Frage mit den Informationen im Kontext überein?
3. KORRIGIERE: Wenn Antworten falsch markiert sind oder die Frage ungenau ist, ÄNDERE es!
4. Falls der Kontext keine relevanten Informationen enthält, gib alles unverändert zurück
5. Beschreibe in "changed" was konkret geändert wurde

BEISPIEL für Änderungen:
- "Richtige Antwort von A nach C korrigiert"
- "Frage präziser formuliert"
- "Falsche Antworten korrigiert basierend auf Dokumentation"

ANTWORT IM EXAKTEN JSON-FORMAT:
{{
    "text": "Verbesserte oder unveränderte Frage",
    "usage": ["CSA", "CIS-ITSM"],
    "answers": [
        {{"text": "Antwort 1", "isCorrect": true}},
        {{"text": "Antwort 2", "isCorrect": false}},
        {{"text": "Antwort 3", "isCorrect": false}},
        {{"text": "Antwort 4", "isCorrect": false}}
    ],
    "explanation": "Verbesserte oder unveränderte Erklärung",
    "changed": "Konkrete Beschreibung der Änderung oder 'keine Änderung nötig'"
}}"""

        # API Call zu DeepSeek
        try:
            client = openai.OpenAI(
                api_key=DEEPSEEK_API_KEY,
                base_url="https://api.deepseek.com"
            )
            
            # Debug: Prompt ausgeben
            print("=== DEBUG: DeepSeek Prompt ===")
            print(f"Frage: {question_data.get('text', '')}")
            print(f"Kontext gefunden: {len(pinecone_context)} Ergebnisse")
            for i, ctx in enumerate(pinecone_context[:3]):  # Nur erste 3 für Debug
                print(f"Kontext {i+1}: {ctx.get('chunk_text', '')[:100]}...")
            print("="*50)
            
            response = client.chat.completions.create(
                model="deepseek-chat",  # DeepSeek Chat Model
                messages=[
                    {"role": "system", "content": "Du bist ein Experte für ServiceNow Quiz-Fragen. Deine Aufgabe ist es, Fragen und Antworten basierend auf gegebener Dokumentation zu KORRIGIEREN und zu VERBESSERN. Achte besonders auf falsch markierte richtige/falsche Antworten! Antworte IMMER im exakten JSON-Format."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,  # Niedrigere Temperatur für konsistentere Ergebnisse
                max_tokens=1500
            )
            
            # Antwort parsen
            content = response.choices[0].message.content.strip()
            
            # Debug: DeepSeek Antwort ausgeben
            print("=== DEBUG: DeepSeek Antwort ===")
            print(content)
            print("="*50)
            
            # JSON extrahieren (falls Text davor/danach steht)
            if '{' in content and '}' in content:
                start = content.find('{')
                end = content.rfind('}') + 1
                json_content = content[start:end]
                improved_data = json.loads(json_content)
                
                # Debug: Geparste Daten ausgeben
                print("=== DEBUG: Geparste Verbesserung ===")
                print(f"Änderung: {improved_data.get('changed', 'Nicht angegeben')}")
                print("="*50)
                
                # Validierung der Antwort
                required_fields = ['text', 'usage', 'answers', 'explanation', 'changed']
                if all(field in improved_data for field in required_fields):
                    # Usage validieren und sicherstellen dass es ein Array ist
                    if not isinstance(improved_data.get('usage'), list):
                        improved_data['usage'] = [improved_data['usage']] if improved_data.get('usage') else ['General']
                    return improved_data
                else:
                    raise ValueError("Unvollständige Antwort von DeepSeek")
            else:
                raise ValueError("Kein gültiges JSON in der Antwort")
                
        except Exception as api_error:
            print(f"DeepSeek API Fehler: {api_error}")
            # Fallback zur Simulation
            pass
        
        # Fallback: Simulation einer DeepSeek Antwort mit Debug-Info
        simulated_response = {
            "text": question_data.get('text', ''),
            "usage": question_data.get('usage', ['General']),
            "answers": question_data.get('answers', []),
            "explanation": question_data.get('explanation', ''),
            "changed": f"Fallback aktiv - {len(pinecone_context)} Kontext-Ergebnisse verfügbar, aber DeepSeek API nicht erreichbar"
        }
        
        print("=== DEBUG: Fallback wird verwendet ===")
        print(f"Verfügbare Pinecone Ergebnisse: {len(pinecone_context)}")
        if pinecone_context:
            print("Erster Kontext-Chunk:", pinecone_context[0].get('chunk_text', '')[:200])
        print("="*50)
        
        return improved_data if 'improved_data' in locals() else simulated_response
        
    except Exception as e:
        print(f"Fehler bei DeepSeek Verbesserung: {e}")
        return {
            "text": question_data.get('text', ''),
            "usage": question_data.get('usage', ['General']),
            "answers": question_data.get('answers', []),
            "explanation": question_data.get('explanation', ''),
            "changed": f"Fehler: {str(e)[:30]}"
        }
