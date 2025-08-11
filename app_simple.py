from flask import Flask, request, render_template_string, redirect, url_for, jsonify, session
from pinecone import Pinecone
import json
from firebase_admin import credentials, firestore
import firebase_admin
import uuid
import random
import openai
import os
import time
import hashlib
import redis
from utils.deepseek import improve_question_with_deepseek

# Redis Configuration
try:
    # Redis Connection mit optimierter Konfiguration
    redis_client = redis.Redis(
        host='localhost',
        port=6379,
        db=0,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5
    )
    # Test der Redis-Verbindung
    redis_client.ping()
    REDIS_AVAILABLE = True
    print("✅ REDIS VERBUNDEN: Cache-System bereit")
except (redis.ConnectionError, redis.TimeoutError) as e:
    print(f"⚠️  REDIS NICHT VERFÜGBAR: {e}")
    print("📝 Fallback: Verwende In-Memory Cache")
    REDIS_AVAILABLE = False

# Cache TTL Konfiguration
CACHE_TTL = {
    'all_questions': 1800,      # 30 Minuten für alle Fragen
    'filtered_questions': 900,   # 15 Minuten für gefilterte Fragen
    'search_results': 600,      # 10 Minuten für Suchergebnisse
    'statistics': 300           # 5 Minuten für Statistiken
}

# Fallback In-Memory Cache (wenn Redis nicht verfügbar)
if not REDIS_AVAILABLE:
    questions_cache = {
        'data': {},  # Speichert die gecachten Fragen-Daten
        'timestamps': {},  # Speichert wann gecacht wurde
        'cache_ttl': 300  # Cache Time-To-Live: 5 Minuten
    }

def get_cache_key(usage_filter='', supervised_filter='', search_query=''):
    """Erstellt einen Cache-Key basierend auf Filtern"""
    key_string = f"usage:{usage_filter}|supervised:{supervised_filter}|search:{search_query}"
    return hashlib.md5(key_string.encode()).hexdigest()

def get_all_questions_cache_key():
    """Cache-Key für ALLE Fragen (ohne Filter)"""
    return 'questions:all'

def get_stats_cache_key(usage_filter='', supervised_filter='', search_query=''):
    """Cache-Key für Statistiken"""
    key_string = f"stats:usage:{usage_filter}|supervised:{supervised_filter}|search:{search_query}"
    return hashlib.md5(key_string.encode()).hexdigest()

def cache_questions_redis(cache_key, questions_data, ttl=None):
    """Speichert Fragen in Redis mit TTL"""
    if not REDIS_AVAILABLE:
        return cache_questions_fallback(cache_key, questions_data)
    
    try:
        if ttl is None:
            ttl = CACHE_TTL.get('filtered_questions', 900)
        
        # JSON-serialisierbare Daten vorbereiten (Firestore DatetimeWithNanoseconds konvertieren)
        serializable_data = []
        for question in questions_data:
            q = question.copy()
            # Konvertiere Firestore Timestamps zu ISO-Strings
            if 'createdAt' in q and hasattr(q['createdAt'], 'isoformat'):
                q['createdAt'] = q['createdAt'].isoformat()
            elif 'createdAt' in q and hasattr(q['createdAt'], 'timestamp'):
                # Firestore DatetimeWithNanoseconds
                q['createdAt'] = q['createdAt'].isoformat()
            serializable_data.append(q)
        
        serialized_data = json.dumps(serializable_data)
        redis_client.setex(cache_key, ttl, serialized_data)
        print(f"📦 REDIS CACHE: {len(questions_data)} Fragen für '{cache_key[:16]}...' gespeichert (TTL: {ttl}s)")
        return True
    except Exception as e:
        print(f"❌ REDIS CACHE ERROR: {e}")
        return cache_questions_fallback(cache_key, questions_data)

def get_cached_questions_redis(cache_key):
    """Lädt Fragen aus Redis"""
    if not REDIS_AVAILABLE:
        return get_cached_questions_fallback(cache_key)
    
    try:
        cached_data = redis_client.get(cache_key)
        if cached_data:
            questions = json.loads(cached_data)
            print(f"⚡ REDIS HIT: {len(questions)} Fragen für '{cache_key[:16]}...' geladen")
            return questions
        print(f"💽 REDIS MISS: Kein Cache für '{cache_key[:16]}...'")
        return None
    except Exception as e:
        print(f"❌ REDIS GET ERROR: {e}")
        return get_cached_questions_fallback(cache_key)

def clear_questions_cache_redis(pattern="questions:*"):
    """Leert Fragen-Cache in Redis"""
    if not REDIS_AVAILABLE:
        return clear_questions_cache_fallback()
    
    try:
        keys = redis_client.keys(pattern)
        if keys:
            redis_client.delete(*keys)
            print(f"🗑️ REDIS CLEAR: {len(keys)} Cache-Keys gelöscht (Pattern: {pattern})")
        else:
            print(f"🗑️ REDIS CLEAR: Keine Keys gefunden für Pattern: {pattern}")
        return True
    except Exception as e:
        print(f"❌ REDIS CLEAR ERROR: {e}")
        return clear_questions_cache_fallback()

def invalidate_related_caches():
    """Invalidiert alle verwandten Caches (nach Updates/Creates)"""
    if REDIS_AVAILABLE:
        try:
            # Alle question-bezogenen Caches löschen
            patterns = ["questions:*", "stats:*", "*questions*"]
            total_deleted = 0
            for pattern in patterns:
                keys = redis_client.keys(pattern)
                if keys:
                    redis_client.delete(*keys)
                    total_deleted += len(keys)
            print(f"🔄 CACHE INVALIDATION: {total_deleted} Keys gelöscht")
        except Exception as e:
            print(f"❌ CACHE INVALIDATION ERROR: {e}")
    else:
        clear_questions_cache_fallback()

# Fallback Funktionen für In-Memory Cache
def cache_questions_fallback(cache_key, questions_data):
    """Fallback: Speichert Fragen im In-Memory Cache"""
    if 'questions_cache' in globals():
        questions_cache['data'][cache_key] = questions_data
        questions_cache['timestamps'][cache_key] = time.time()
        print(f"📦 FALLBACK CACHE: {len(questions_data)} Fragen für '{cache_key[:16]}...' gespeichert")
        return True
    return False

def get_cached_questions_fallback(cache_key):
    """Fallback: Lädt Fragen aus In-Memory Cache"""
    if 'questions_cache' not in globals():
        return None
    
    if cache_key in questions_cache['data'] and is_cache_valid_fallback(cache_key):
        data = questions_cache['data'][cache_key]
        print(f"⚡ FALLBACK HIT: {len(data)} Fragen für '{cache_key[:16]}...' geladen")
        return data
    return None

def is_cache_valid_fallback(cache_key):
    """Fallback: Prüft ob In-Memory Cache noch gültig ist"""
    if 'questions_cache' not in globals() or cache_key not in questions_cache['timestamps']:
        return False
    
    cache_time = questions_cache['timestamps'][cache_key]
    current_time = time.time()
    return (current_time - cache_time) < questions_cache['cache_ttl']

def safe_sort_key(question):
    """Sichere Sortierung für createdAt Felder verschiedener Typen"""
    created_at = question.get('createdAt', '')
    
    if not created_at:
        return ''
    
    # Wenn es bereits ein String ist, direkt zurückgeben
    if isinstance(created_at, str):
        return created_at
    
    # Wenn es ein datetime-ähnliches Objekt ist, zu ISO String konvertieren
    try:
        if hasattr(created_at, 'isoformat'):
            return created_at.isoformat()
        elif hasattr(created_at, 'timestamp'):
            # Firestore DatetimeWithNanoseconds
            return created_at.isoformat()
        else:
            return str(created_at)
    except Exception:
        return str(created_at)

def filter_questions_client_side(all_questions, usage_filter='', supervised_filter=''):
    """Filtert Fragen client-seitig basierend auf Filtern"""
    filtered = all_questions[:]
    
    # Usage-Filter anwenden
    if usage_filter:
        filtered = [q for q in filtered if usage_filter in q.get('usage', [])]
    
    # Supervised-Filter anwenden
    if supervised_filter == 'true':
        filtered = [q for q in filtered if q.get('supervised', False) == True]
    elif supervised_filter == 'false':
        filtered = [q for q in filtered if q.get('supervised', False) == False]
    
    return filtered

# Wrapper-Funktionen für Kompatibilität
def cache_questions(cache_key, questions_data, ttl=None):
    """Wrapper für Redis Cache Funktion"""
    return cache_questions_redis(cache_key, questions_data, ttl)

def get_cached_questions(cache_key):
    """Wrapper für Redis Get Funktion"""
    return get_cached_questions_redis(cache_key)

def clear_questions_cache():
    """Wrapper für Redis Clear Funktion"""
    return clear_questions_cache_redis()

def clear_questions_cache_fallback():
    """Fallback: Leert In-Memory Cache"""
    if 'questions_cache' in globals():
        questions_cache['data'].clear()
        questions_cache['timestamps'].clear()
        print("🗑️ FALLBACK CLEAR: In-Memory Cache geleert")
        return True
    return False

def create_question_with_deepseek(context_text):
    """Erstellt eine neue Quiz-Frage mit DeepSeek basierend auf Kontext"""
    try:
        prompt = f"""You are a ServiceNow quiz expert. Create a complete quiz question based on the provided context. 

IMPORTANT: ALL CONTENT MUST BE IN ENGLISH!

CONTEXT FROM DOCUMENTATION:
{context_text}

TASK: Create a complete ServiceNow quiz question with the following exact structure:

IMPORTANT REQUIREMENTS:
1. USAGE: Must be an array! Choose suitable categories from: ["CSA", "CIS-ITSM", "CAD", "CIS-APM", "CIS-CSM", "CIS-GRC"]
2. ANSWERS: Create 4-7 answer options
3. CORRECT ANSWERS: 1-2 correct answers, RANDOMLY distributed in the array (NOT at the beginning!)
4. EXPLANATION: Must contain HTML tags! Use <strong>, <em>, <ul>, <li>, <br> for formatting
5. SUPERVISED: Set to false (new questions are initially unsupervised)
6. INACTIVE: Set to false (new questions are active)
7. LANGUAGE: ALL text content must be in ENGLISH!
8. RANDOMIZATION: Mix correct and incorrect answers randomly in the answers array!

EXAMPLE of correct structure:
{{
    "text": "What is the main purpose of ServiceNow Incident Management?",
    "usage": ["CIS-ITSM", "CSA"],
    "answers": [
        {{"text": "Cost control for IT services", "isCorrect": false}},
        {{"text": "Restore normal service operation", "isCorrect": true}},
        {{"text": "Conduct user training", "isCorrect": false}},
        {{"text": "SLA monitoring and reporting", "isCorrect": true}},
        {{"text": "Manage hardware inventory", "isCorrect": false}}
    ],
    "explanation": "<strong>Incident Management</strong> aims to:<ul><li>Quick <em>restoration</em> of service operation</li><li>Minimize <strong>impact</strong> on business</li><li>SLA-compliant <em>handling</em> of incidents</li></ul><br>Cost control belongs to <strong>Financial Management</strong>.",
    "supervised": false,
    "inactive": false
}}

ANSWER IN EXACT JSON FORMAT (ALL IN ENGLISH):
{{
    "text": "Your question here",
    "usage": ["Category1", "Category2"],
    "answers": [
        {{"text": "Answer 1", "isCorrect": true}},
        {{"text": "Answer 2", "isCorrect": false}},
        {{"text": "Answer 3", "isCorrect": false}},
        {{"text": "Answer 4", "isCorrect": false}}
    ],
    "explanation": "<strong>Explanation</strong> with <em>HTML tags</em>:<ul><li>Point 1</li><li>Point 2</li></ul>",
    "supervised": false,
    "inactive": false
}}"""

        # API Call zu DeepSeek
        try:
            import openai
            client = openai.OpenAI(
                api_key="sk-c9d9734606b54a1ab5ee8752f8b3c31c",
                base_url="https://api.deepseek.com"
            )
            
            print("=== DEBUG: DeepSeek Fragenerstellung ===")
            print(f"Kontext: {context_text[:200]}...")
            print("="*50)
            
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {"role": "system", "content": "You are a ServiceNow quiz expert. Create precise, technical questions based on ServiceNow documentation. ALWAYS respond in EXACT JSON format with correct structure. ALL CONTENT MUST BE IN ENGLISH LANGUAGE."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                max_tokens=2000
            )
            
            content = response.choices[0].message.content.strip()
            
            print("=== DEBUG: DeepSeek Antwort ===")
            print(content)
            print("="*50)
            
            # JSON extrahieren
            if '{' in content and '}' in content:
                start = content.find('{')
                end = content.rfind('}') + 1
                json_content = content[start:end]
                question_data = json.loads(json_content)
                
                # Validierung
                required_fields = ['text', 'usage', 'answers', 'explanation', 'supervised', 'inactive']
                if all(field in question_data for field in required_fields):
                    # Usage muss Array sein
                    if not isinstance(question_data['usage'], list):
                        question_data['usage'] = [question_data['usage']] if question_data['usage'] else ['General']
                    
                    # Antworten durchmischen (shuffle) um richtige Antworten zufällig zu verteilen
                    import random
                    if 'answers' in question_data and isinstance(question_data['answers'], list):
                        random.shuffle(question_data['answers'])
                    
                    return question_data
                else:
                    raise ValueError("Unvollständige Antwort von DeepSeek")
            else:
                raise ValueError("Kein gültiges JSON in der Antwort")
                
        except Exception as api_error:
            print(f"DeepSeek API Fehler: {api_error}")
            # Fallback
            pass
        
        # Fallback: Basis-Frage
        return {
            "text": "Based on the provided context - what is the main purpose of this ServiceNow functionality?",
            "usage": ["General"],
            "answers": [
                {"text": "Business process automation", "isCorrect": True},
                {"text": "Database optimization", "isCorrect": False},
                {"text": "User management", "isCorrect": False},
                {"text": "Network configuration", "isCorrect": False}
            ],
            "explanation": "<strong>ServiceNow</strong> focuses on:<ul><li><em>Workflow automation</em></li><li>ITSM processes</li><li>Digital transformation</li></ul><br>For more details, see the <strong>official documentation</strong>.",
            "supervised": False,
            "inactive": False
        }
        
    except Exception as e:
        print(f"Fehler bei DeepSeek Fragenerstellung: {e}")
        return {
            "text": f"Error during question generation: {str(e)[:50]}",
            "usage": ["General"],
            "answers": [
                {"text": "Answer 1", "isCorrect": True},
                {"text": "Answer 2", "isCorrect": False}
            ],
            "explanation": "<strong>Error</strong> during generation.",
            "supervised": False,
            "inactive": False
        }

app = Flask(__name__)
app.secret_key = 'your-secret-key-for-sessions-12345'  # Für Session-Management

# Pinecone Setup
api_key = "pcsk_3RRGaT_B6aeVABa8oMtBZLVuFfhmHkLFCbMbzixqXJatUAsQYXRpFMD4uEMDsP5fZQUE4J"
index_host = "developer-quickstart-py-8773451.svc.aped-4627-b74a.pinecone.io"
pc = Pinecone(api_key=api_key)
index = pc.Index(host=index_host)

# Initialize Firebase only once
if not firebase_admin._apps:
    cred = credentials.Certificate('./firebase/cred.json')
    firebase_admin.initialize_app(cred)

db = firestore.client()

def format_results(response_data):
    """Format Pinecone response into user-friendly HTML"""
    try:
        print("Response type:", type(response_data))
        print("Response data:", response_data)

        # Falls Pinecone-Objekt, versuche to_dict
        if hasattr(response_data, 'to_dict'):
            data = response_data.to_dict()
        elif isinstance(response_data, dict):
            data = response_data
        elif isinstance(response_data, str):
            data = json.loads(response_data)
        else:
            return f'<div class="raw-json"><pre>{json.dumps(str(response_data), indent=2, default=str)}</pre></div>'

        hits = data.get('result', {}).get('hits', [])

        html = '<div class="results-container">'
        if hits and len(hits) > 0:
            # Sammle alle Texte für den Kopieren-Button
            all_texts = []
            for hit in hits:
                chunk_text = hit.get("fields", {}).get("chunk_text", "")
                if chunk_text:
                    all_texts.append(chunk_text)
            
            # Kopieren-Button und Frage generieren Button
            if all_texts:
                combined_text = "\n\n---\n\n".join(all_texts)
                html += f'''
                <div class="copy-section">
                    <button onclick="copyAllTexts()" class="copy-btn">📋 Alle Texte kopieren ({len(all_texts)} Dokumente)</button>
                    <button onclick="generateQuestion()" class="generate-btn" id="generate-btn">🤖 Frage generieren (DeepSeek)</button>
                    <div id="copy-status" class="copy-status"></div>
                    <div id="generate-status" class="generate-status"></div>
                </div>
                <script>
                function copyAllTexts() {{
                    const text = `{combined_text.replace('`', '\\`').replace('$', '\\$')}`;
                    navigator.clipboard.writeText(text).then(function() {{
                        const status = document.getElementById('copy-status');
                        status.textContent = '✅ Kopiert!';
                        status.style.color = '#38a169';
                        setTimeout(() => {{
                            status.textContent = '';
                        }}, 2000);
                    }}).catch(function(err) {{
                        const status = document.getElementById('copy-status');
                        status.textContent = '❌ Fehler beim Kopieren';
                        status.style.color = '#c53030';
                    }});
                }}
                
                function generateQuestion() {{
                    const btn = document.getElementById('generate-btn');
                    const status = document.getElementById('generate-status');
                    
                    // Button deaktivieren und Status anzeigen
                    btn.disabled = true;
                    btn.textContent = '🔄 Generiere Frage...';
                    status.textContent = '⏳ DeepSeek erstellt eine Frage basierend auf den Suchergebnissen...';
                    status.style.color = '#3182ce';
                    
                    const context = `{combined_text.replace('`', '\\`').replace('$', '\\$')}`;
                    
                    fetch('/create-question', {{
                        method: 'POST',
                        headers: {{
                            'Content-Type': 'application/json',
                        }},
                        body: JSON.stringify({{ context: context }})
                    }})
                    .then(response => response.json())
                    .then(data => {{
                        if (data.success) {{
                            status.textContent = '✅ Frage erfolgreich erstellt! Weiterleitung...';
                            status.style.color = '#38a169';
                            setTimeout(() => {{
                                window.location.href = '/new-question';
                            }}, 1000);
                        }} else {{
                            status.textContent = '❌ Fehler: ' + (data.error || 'Unbekannter Fehler');
                            status.style.color = '#c53030';
                            btn.disabled = false;
                            btn.textContent = '🤖 Frage generieren (DeepSeek)';
                        }}
                    }})
                    .catch(error => {{
                        console.error('Error:', error);
                        status.textContent = '❌ Netzwerkfehler beim Generieren der Frage';
                        status.style.color = '#c53030';
                        btn.disabled = false;
                        btn.textContent = '🤖 Frage generieren (DeepSeek)';
                    }});
                }}
                </script>
                '''
            
            for i, hit in enumerate(hits, 1):
                fields = hit.get('fields', {})
                html += f'''
                <div class="result-card">
                    <div class="result-header">
                        <span class="result-number">#{i}</span>
                        {f'<span class="badge">{fields["category"]}</span>' if 'category' in fields else ''}
                    </div>
                    <div class="chunk-text">{fields.get('chunk_text', '')}</div>
                    <div class="result-footer">
                        <span class="score">Score: {hit.get('_score', 'N/A'):.3f}</span>
                        {f'<span class="id">ID: {hit["_id"]}</span>' if '_id' in hit else ''}
                    </div>
                </div>
                '''
        else:
            html += '<div class="no-results">No matches found</div>'
        html += '</div>'
        return html
    except Exception as e:
        print(f"Error in format_results: {e}")
        return f'''
        <div class="error">Error formatting results: {str(e)}</div>
        <div class="raw-json">
            <h3>Raw Response:</h3>
            <pre>{json.dumps(str(response_data), indent=2, default=str)}</pre>
        </div>
        '''

HTML = '''
<!doctype html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Pinecone Search</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        
        .container {
            background: white;
            border-radius: 20px;
            box-shadow: 0 20px 40px rgba(0,0,0,0.1);
            padding: 40px;
            max-width: 800px;
            width: 100%;
        }
        
        h1 {
            color: #333;
            font-size: 2.5rem;
            font-weight: 700;
            text-align: center;
            margin-bottom: 30px;
            background: linear-gradient(135deg, #667eea, #764ba2);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        
        .nav {
            text-align: center;
            margin-bottom: 30px;
        }
        
        .nav a {
            color: #667eea;
            text-decoration: none;
            font-weight: 600;
            margin: 0 12px;
            font-size: 1.1rem;
        }
        
        .search-form {
            margin-bottom: 30px;
        }
        
        .input-group {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
        }
        
        input[type="text"] {
            flex: 1;
            padding: 15px 20px;
            border: 2px solid #e1e5e9;
            border-radius: 12px;
            font-size: 16px;
            transition: all 0.3s ease;
            outline: none;
        }
        
        input[type="text"]:focus {
            border-color: #667eea;
            box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
        }
        
        button {
            background: linear-gradient(135deg, #667eea, #764ba2);
            color: white;
            border: none;
            padding: 15px 30px;
            border-radius: 12px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            white-space: nowrap;
        }
        
        button:hover {
            transform: translateY(-2px);
            box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
        }
        
        .results {
            background: #f8f9fa;
            border-radius: 12px;
            padding: 20px;
            border-left: 4px solid #667eea;
        }
        
        .results h2 {
            color: #333;
            font-size: 1.5rem;
            margin-bottom: 15px;
            font-weight: 600;
        }
        
        .results-container {
            display: flex;
            flex-direction: column;
            gap: 20px;
        }
        
        .result-card {
            background: white;
            border-radius: 12px;
            padding: 28px 28px 18px 28px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.05);
            border: 1px solid #e1e5e9;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }
        
        .result-header {
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 8px;
        }
        
        .result-number {
            background: linear-gradient(135deg, #667eea, #764ba2);
            color: white;
            padding: 5px 12px;
            border-radius: 20px;
            font-weight: 600;
            font-size: 14px;
        }
        
        .badge {
            background: #e0e7ff;
            color: #3730a3;
            padding: 4px 14px;
            border-radius: 16px;
            font-size: 14px;
            font-weight: 600;
            margin-left: 8px;
        }
        
        .chunk-text {
            font-size: 1.25rem;
            color: #22223b;
            line-height: 1.7;
            margin-bottom: 8px;
            margin-top: 2px;
            word-break: break-word;
        }
        
        .result-footer {
            display: flex;
            align-items: center;
            gap: 18px;
            margin-top: 8px;
        }
        
        .score {
            color: #64748b;
            font-size: 13px;
            background: #f1f5f9;
            border-radius: 10px;
            padding: 2px 10px;
        }
        
        .id {
            color: #a0aec0;
            font-size: 12px;
            font-family: monospace;
            margin-left: auto;
        }
        
        .error {
            background: #fed7d7;
            color: #c53030;
            padding: 15px;
            border-radius: 8px;
            border-left: 4px solid #c53030;
        }
        
        .no-results {
            text-align: center;
            color: #718096;
            font-style: italic;
            padding: 20px;
        }
        
        .copy-section {
            margin-bottom: 20px;
            text-align: center;
        }

        .copy-btn {
            background: linear-gradient(135deg, #667eea, #764ba2);
            color: white;
            border: none;
            padding: 10px 20px;
            border-radius: 10px;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            white-space: nowrap;
            margin-right: 10px;
        }

        .copy-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
        }

        .generate-btn {
            background: linear-gradient(135deg, #10b981, #059669);
            color: white;
            border: none;
            padding: 10px 20px;
            border-radius: 10px;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            white-space: nowrap;
            margin-left: 10px;
        }

        .generate-btn:hover:not(:disabled) {
            transform: translateY(-2px);
            box-shadow: 0 10px 20px rgba(16, 185, 129, 0.3);
        }

        .generate-btn:disabled {
            opacity: 0.6;
            cursor: not-allowed;
            transform: none;
        }

        .copy-status, .generate-status {
            margin-top: 10px;
            font-size: 14px;
            color: #38a169;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="nav">
            <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a> | <a href="/upload-document">📄 Dokument Upload</a>
        </div>
        <h1>🔍 Pinecone Search</h1>
        
        <form method="post" class="search-form">
            <div class="input-group">
                <input type="text" name="query" placeholder="Enter your search query..." required>
                <input type="number" name="top_k" min="1" max="20" value="{{ top_k|default(2) }}" style="width:80px; margin-right:10px;" placeholder="top_k">
                <button type="submit">Search</button>
            </div>
        </form>
        
        {% if results %}
            <div class="results">
                <h2>📋 Results</h2>
                {% if results.startswith("Error:") %}
                    <div class="error">{{ results }}</div>
                {% elif results == "No results found" %}
                    <div class="no-results">{{ results }}</div>
                {% else %}
                    {{ results | safe }}
                {% endif %}
            </div>
        {% endif %}
    </div>
</body>
</html>
'''

@app.route('/', methods=['GET', 'POST'])
def search():
    results = None
    top_k = 2
    if request.method == 'POST':
        user_query = request.form['query']
        try:
            top_k = int(request.form.get('top_k', 2))
        except Exception:
            top_k = 2
        try:
            response = index.search(
                namespace="example-namespace",
                query={"inputs": {"text": user_query}, "top_k": top_k},
                fields=["category", "chunk_text"]
            )
            if response:
                results = format_results(response)
            else:
                results = "No results found"
        except Exception as e:
            results = f"Error: {e}"
    return render_template_string(HTML, results=results, top_k=top_k)

@app.route('/quiz', methods=['GET', 'POST'])
def quiz():
    # Filter-Parameter auslesen
    usage_filter = request.args.get('usage', '')
    supervised_filter = request.args.get('supervised', '')
    search_query = request.args.get('search', '').strip()
    page = int(request.args.get('page', 1))
    per_page = 20
    
    try:
        # INTELLIGENTE REDIS-FIRST STRATEGIE
        print(f"🧠 REDIS-FIRST STRATEGIE: Prüfe zuerst ob alle Fragen im Cache sind...")
        
        # 1. Prüfe ob wir ALLE Fragen im Redis/Cache haben
        all_questions_cache_key = get_all_questions_cache_key()
        all_questions_cached = get_cached_questions(all_questions_cache_key)
        
        if all_questions_cached is not None:
            print(f"🎯 CACHE HIT für ALLE Fragen: {len(all_questions_cached)} Fragen - verwende client-seitiges Filtern")
            
            # Client-seitiges Filtern auf gecachte Daten
            if search_query:
                # Text-Suche + Filter
                filtered_by_usage_supervised = filter_questions_client_side(all_questions_cached, usage_filter, supervised_filter)
                search_lower = search_query.lower()
                filtered_questions = [
                    q for q in filtered_by_usage_supervised 
                    if search_lower in q.get('text', '').lower()
                ]
                
                # Sortierung manuell nach createdAt
                if filtered_questions:
                    filtered_questions.sort(key=safe_sort_key, reverse=True)
                
                # Pagination
                total_found = len(filtered_questions)
                start_index = (page - 1) * per_page
                end_index = start_index + per_page
                all_questions_up_to_page = filtered_questions[start_index:end_index]
                has_next = end_index < total_found
                
                print(f"📊 CLIENT-FILTER SUCHERGEBNIS: {total_found} Fragen gefunden, zeige {len(all_questions_up_to_page)} auf Seite {page}")
                
            elif usage_filter or supervised_filter:
                # Nur Filter (ohne Suche)
                all_questions = filter_questions_client_side(all_questions_cached, usage_filter, supervised_filter)
                
                # Sortierung manuell nach createdAt
                if all_questions:
                    all_questions.sort(key=safe_sort_key, reverse=True)
                
                # Pagination
                total_found = len(all_questions)
                start_index = (page - 1) * per_page
                end_index = start_index + per_page
                all_questions_up_to_page = all_questions[start_index:end_index]
                has_next = end_index < total_found
                
                print(f"📊 CLIENT-FILTER ERGEBNIS: {total_found} gefilterte Fragen, zeige {len(all_questions_up_to_page)} auf Seite {page}")
                
            else:
                # Keine Filter - normale Pagination auf alle gecachten Fragen
                all_questions_cached.sort(key=safe_sort_key, reverse=True)
                start_index = (page - 1) * per_page
                end_index = start_index + per_page
                all_questions_up_to_page = all_questions_cached[start_index:end_index]
                has_next = end_index < len(all_questions_cached)
                
                print(f"📊 CACHE PAGINATION: zeige {len(all_questions_up_to_page)} von {len(all_questions_cached)} auf Seite {page}")
                
        else:
            # CACHE MISS: Lade ALLE Fragen und fülle Cache neu
            print(f"💽 CACHE MISS: Alle Fragen nicht gecacht - lade ALLE Fragen neu")
            print(f"📄 NORMALE PAGINATION: Seite {page} mit {per_page} Fragen")
            
            # Prüfe ob wir Filter haben - aber lade trotzdem ALLE Fragen für client-seitige Filter
            if usage_filter or supervised_filter:
                print(f"📄 FILTER AKTIV - ABER: Lade ALLE Fragen für client-seitige Filter statt Database-Filter")
            else:
                print(f"📄 KEINE FILTER: Lade alle Fragen für client-seitige Filter")
            
            # IMMER alle Fragen laden für client-seitige Filter
            questions_ref = db.collection('questions')
            try:
                docs = questions_ref.order_by('createdAt', direction=firestore.Query.DESCENDING).stream()
                all_questions_loaded = []
                for doc in docs:
                    question = doc.to_dict()
                    question['id'] = doc.id
                    all_questions_loaded.append(question)
                
                print(f"💽 ALLE {len(all_questions_loaded)} Fragen aus Database geladen")
                
                # Cache füllen
                cache_questions(all_questions_cache_key, all_questions_loaded)
                print(f"📦 ALLE {len(all_questions_loaded)} Fragen in Redis gespeichert für client-seitige Filter")
                
                # Jetzt client-seitige Filterung anwenden
                if search_query:
                    # Text-Suche + Filter
                    filtered_by_usage_supervised = filter_questions_client_side(all_questions_loaded, usage_filter, supervised_filter)
                    search_lower = search_query.lower()
                    filtered_questions = [
                        q for q in filtered_by_usage_supervised 
                        if search_lower in q.get('text', '').lower()
                    ]
                    
                    # Sortierung manuell nach createdAt
                    if filtered_questions:
                        filtered_questions.sort(key=safe_sort_key, reverse=True)
                    
                    # Pagination
                    total_found = len(filtered_questions)
                    start_index = (page - 1) * per_page
                    end_index = start_index + per_page
                    all_questions_up_to_page = filtered_questions[start_index:end_index]
                    has_next = end_index < total_found
                    
                    print(f"📊 CLIENT-FILTER SUCHERGEBNIS: {total_found} Fragen gefunden, zeige {len(all_questions_up_to_page)} auf Seite {page}")
                    
                elif usage_filter or supervised_filter:
                    # Nur Filter (ohne Suche)
                    all_questions = filter_questions_client_side(all_questions_loaded, usage_filter, supervised_filter)
                    
                    # Sortierung manuell nach createdAt
                    if all_questions:
                        all_questions.sort(key=safe_sort_key, reverse=True)
                    
                    # Pagination
                    total_found = len(all_questions)
                    start_index = (page - 1) * per_page
                    end_index = start_index + per_page
                    all_questions_up_to_page = all_questions[start_index:end_index]
                    has_next = end_index < total_found
                    
                    print(f"📊 CLIENT-FILTER ERGEBNIS: {total_found} gefilterte Fragen, zeige {len(all_questions_up_to_page)} auf Seite {page}")
                    
                else:
                    # Keine Filter - normale Pagination auf alle geladenen Fragen
                    all_questions_loaded.sort(key=safe_sort_key, reverse=True)
                    start_index = (page - 1) * per_page
                    end_index = start_index + per_page
                    all_questions_up_to_page = all_questions_loaded[start_index:end_index]
                    has_next = end_index < len(all_questions_loaded)
                    
                    print(f"📊 NORMALE PAGINATION: zeige {len(all_questions_up_to_page)} von {len(all_questions_loaded)} auf Seite {page}")
                
            except Exception as e:
                print(f"❌ FEHLER beim Laden aller Fragen: {str(e)}")
                # Fallback: leere Liste
                all_questions_up_to_page = []
                has_next = False
        
        # Die aktuell angezeigten Fragen (bereits paginiert)
        questions = all_questions_up_to_page
        
    except Exception as e:
        print(f"❌ FEHLER in Quiz-Route: {str(e)}")
        # Fallback: Lade Basic-Fragen
        try:
            docs = db.collection('questions').limit(per_page).stream()
            questions = []
            for doc in docs:
                q = doc.to_dict()
                q['id'] = doc.id
                questions.append(q)
            has_next = False
            all_questions_up_to_page = questions
        except Exception as e2:
            print(f"❌ FALLBACK FEHLER: {str(e2)}")
            questions = []
            has_next = False
            all_questions_up_to_page = []
    
    # Statistiken berechnen (mit Cache-Optimierung)
    try:
        # INTELLIGENTE STATISTIK-BERECHNUNG mit Cache-First
        if all_questions_cached is not None:
            # Verwende gecachte ALLE Fragen und filtere client-seitig
            print(f"📊 STATISTIKEN (aus ALL-QUESTIONS Cache): {len(all_questions_cached)} Fragen")
            
            if search_query:
                # Text-Suche + Filter auf gecachte Daten
                filtered_by_usage_supervised = filter_questions_client_side(all_questions_cached, usage_filter, supervised_filter)
                search_lower = search_query.lower()
                all_questions_for_stats = [
                    q for q in filtered_by_usage_supervised 
                    if search_lower in q.get('text', '').lower()
                ]
                print(f"📊 CLIENT-FILTER für Statistiken: {len(all_questions_for_stats)} Fragen nach Suche und Filter")
            else:
                # Nur Filter auf gecachte Daten
                all_questions_for_stats = filter_questions_client_side(all_questions_cached, usage_filter, supervised_filter)
                print(f"📊 CLIENT-FILTER für Statistiken: {len(all_questions_for_stats)} Fragen nach Filter")
                
        elif search_query:
            # Bei Suche: Verwende bereits geladene und gefilterte Daten für Statistiken
            if 'filtered_questions' in locals():
                all_questions_for_stats = filtered_questions
                print(f"📊 STATISTIKEN (aus Suchergebnissen): {len(all_questions_for_stats)} Fragen")
            else:
                # Fallback: Cache oder Firestore
                cache_key = get_cache_key(usage_filter, supervised_filter)
                cached_questions = get_cached_questions(cache_key)
                if cached_questions is not None:
                    # Text-Suche auf gecachte Daten anwenden
                    search_lower = search_query.lower()
                    all_questions_for_stats = [
                        q for q in cached_questions 
                        if search_lower in q.get('text', '').lower()
                    ]
                    print(f"📊 STATISTIKEN (aus Cache): {len(all_questions_for_stats)} Fragen")
                else:
                    # Letzter Fallback: Firestore
                    stats_ref = db.collection("questions")
                    if usage_filter:
                        stats_ref = stats_ref.where('usage', 'array_contains', usage_filter)
                    
                    all_docs_for_stats = stats_ref.stream()
                    all_questions_for_stats = []
                    for doc in all_docs_for_stats:
                        q_data = doc.to_dict()
                        all_questions_for_stats.append(q_data)
                    
                    # Text-Suche anwenden
                    search_lower = search_query.lower()
                    all_questions_for_stats = [
                        q for q in all_questions_for_stats 
                        if search_lower in q.get('text', '').lower()
                    ]
                    print(f"📊 STATISTIKEN (aus Firestore Fallback): {len(all_questions_for_stats)} Fragen")
        else:
            # Normale Statistiken (ohne Suche) - versuche Cache zu verwenden
            if usage_filter or supervised_filter:
                # Mit Filtern: Cache verwenden oder Firestore laden
                cache_key = get_cache_key(usage_filter, supervised_filter)
                cached_questions = get_cached_questions(cache_key)
                if cached_questions is not None:
                    all_questions_for_stats = cached_questions
                    print(f"📊 STATISTIKEN (aus Filter-Cache): {len(all_questions_for_stats)} Fragen")
                else:
                    # Lade gefilterte Fragen von Firestore
                    stats_ref = db.collection("questions")
                    if usage_filter:
                        stats_ref = stats_ref.where('usage', 'array_contains', usage_filter)
                    if supervised_filter == 'true':
                        stats_ref = stats_ref.where('supervised', '==', True)
                    elif supervised_filter == 'false':
                        stats_ref = stats_ref.where('supervised', '==', False)
                    
                    all_docs_for_stats = stats_ref.stream()
                    all_questions_for_stats = []
                    for doc in all_docs_for_stats:
                        q_data = doc.to_dict()
                        all_questions_for_stats.append(q_data)
                    print(f"📊 STATISTIKEN (aus Firestore mit Filtern): {len(all_questions_for_stats)} Fragen")
            else:
                # Ohne Filter: Verwende bereits geladene Daten oder Firestore
                if 'all_questions_loaded' in locals():
                    all_questions_for_stats = all_questions_loaded
                    print(f"📊 STATISTIKEN (aus geladenen Daten): {len(all_questions_for_stats)} Fragen")
                else:
                    # Lade von Firestore
                    stats_ref = db.collection("questions")
                    all_docs_for_stats = stats_ref.stream()
                    all_questions_for_stats = []
                    for doc in all_docs_for_stats:
                        q_data = doc.to_dict()
                        all_questions_for_stats.append(q_data)
                    print(f"📊 STATISTIKEN (aus Firestore): {len(all_questions_for_stats)} Fragen")
        
        # Supervised/Unsupervised zählen
        total_supervised = 0
        total_unsupervised = 0
        
        for q_data in all_questions_for_stats:
            if q_data.get('supervised', False):
                total_supervised += 1
            else:
                total_unsupervised += 1
                
        print(f"📊 FINAL STATISTIKEN: {len(all_questions_for_stats)} gesamt, {total_supervised} supervised, {total_unsupervised} unsupervised")
                
    except Exception as e:
        print(f"Fehler bei Statistik-Berechnung: {e}")
        # Fallback: Verwende die geladenen Fragen
        total_supervised = sum(1 for q in questions if q.get('supervised', False))
        total_unsupervised = len(questions) - total_supervised

    quiz_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>Quiz Fragen</title>
        <style>
            body { background: #f5f5f5; font-family: Arial, sans-serif; margin: 20px; }
            .container { max-width: 900px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; }
            h1 { color: #333; text-align: center; }
            .nav { text-align: center; margin-bottom: 20px; }
            .nav a { color: #007bff; text-decoration: none; margin: 0 10px; }
            .filter-buttons { text-align: center; margin-bottom: 20px; }
            .filter-btn { background: #007bff; color: white; border: none; padding: 10px 20px; margin: 5px; border-radius: 5px; cursor: pointer; text-decoration: none; display: inline-block; }
            .filter-btn:hover { background: #0056b3; }
            .filter-btn.active { background: #28a745; }
            .question-card { background: #f8f9fa; border-radius: 8px; padding: 20px; margin-bottom: 20px; border: 2px solid #ddd; cursor: pointer; transition: all 0.3s; position: relative; }
            .question-card:hover { background: #e6f3ff; transform: translateY(-2px); box-shadow: 0 4px 8px rgba(0,102,204,0.3); border-color: #0066cc; }
            .question-card:active { transform: translateY(0); box-shadow: 0 2px 4px rgba(0,102,204,0.2); }
            .question { font-size: 1.1rem; font-weight: bold; margin-bottom: 10px; color: #007bff; pointer-events: none; }
            .answer { background: white; padding: 8px 12px; margin: 5px 0; border-radius: 5px; border: 1px solid #eee; pointer-events: none; }
            .answer.correct { background: #d4edda; border-color: #c3e6cb; }
            .explanation { background: #e9ecef; padding: 10px; margin-top: 10px; border-radius: 5px; font-size: 0.9rem; pointer-events: none; }
            .question-count { text-align: center; margin-bottom: 15px; color: #666; font-weight: bold; }
            .click-hint { background: #e6f3ff; border: 1px solid #0066cc; border-radius: 5px; padding: 8px; margin: 10px 0; font-size: 0.9rem; color: #0066cc; text-align: center; font-weight: bold; }
            .stats-section { background: #f8f9fa; border-radius: 8px; padding: 15px; margin: 15px 0; border: 1px solid #dee2e6; }
            .stats-info { text-align: center; margin-bottom: 10px; font-size: 1rem; color: #495057; }
            .supervised-filter { text-align: center; }
            .filter-supervised { background: #6c757d; color: white; border: none; padding: 5px 12px; margin: 2px; border-radius: 4px; cursor: pointer; text-decoration: none; display: inline-block; font-size: 0.85rem; }
            .filter-supervised:hover { background: #5a6268; }
            .filter-supervised.active { background: #007bff; }
            .pagination { text-align: center; margin: 20px 0; }
            .page-btn { background: #007bff; color: white; border: none; padding: 8px 16px; margin: 0 5px; border-radius: 5px; cursor: pointer; text-decoration: none; display: inline-block; }
            .page-btn:hover { background: #0056b3; }
            .page-info { margin: 0 15px; font-weight: bold; color: #495057; }
            .question-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; }
            .supervised-badge { background: #28a745; color: white; padding: 3px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: bold; margin-left: 10px; white-space: nowrap; }
            .status-badge { padding: 3px 8px; border-radius: 12px; font-size: 0.75rem; font-weight: bold; margin-left: 5px; white-space: nowrap; }
            .status-active { background: #28a745; color: white; }
            .status-inactive { background: #dc3545; color: white; }
            .search-section { background: #f8f9fa; border-radius: 8px; padding: 15px; margin: 15px 0; border: 1px solid #dee2e6; }
            .search-input-group { display: flex; gap: 10px; align-items: center; }
            .search-input { flex: 1; padding: 8px 12px; border: 1px solid #ced4da; border-radius: 4px; font-size: 14px; }
            .search-input:focus { border-color: #007bff; outline: none; box-shadow: 0 0 0 2px rgba(0,123,255,0.25); }
            .search-btn { background: #007bff; color: white; border: none; padding: 8px 16px; border-radius: 4px; cursor: pointer; font-size: 14px; }
            .search-btn:hover { background: #0056b3; }
            .clear-search-btn { background: #6c757d; color: white; padding: 8px 12px; border-radius: 4px; text-decoration: none; font-size: 14px; }
            .clear-search-btn:hover { background: #5a6268; color: white; }
        </style>
        <script>
        function openEditForm(questionId) {
            console.log('Klick erkannt für Frage:', questionId);
            
            // Versuche zuerst ein Popup zu öffnen
            try {
                var newWindow = window.open('/edit-question/' + questionId, '_blank', 'width=900,height=700,scrollbars=yes,resizable=yes');
                
                // Prüfe nach kurzer Zeit ob das Popup geöffnet wurde
                setTimeout(function() {
                    if (!newWindow || newWindow.closed || typeof newWindow.closed == 'undefined') {
                        // Popup wurde blockiert - nutze direkte Navigation
                        console.log('Popup blockiert, verwende direkte Navigation');
                        if (confirm('Popup wurde blockiert. Möchtest du die Bearbeitung in diesem Tab öffnen?')) {
                            window.location.href = '/edit-question/' + questionId;
                        }
                    }
                }, 100);
            } catch (e) {
                // Fallback bei Fehlern
                console.log('Popup-Fehler:', e);
                window.location.href = '/edit-question/' + questionId;
            }
            
            return false;
        }
        
        // Alternative: Direkte Navigation falls Popup nicht funktioniert
        function openEditFormDirect(questionId) {
            window.location.href = '/edit-question/' + questionId;
        }
        </script>
    </head>
    <body>
        <div class="container">
            <div class="nav">
                <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a> | <a href="/upload-document">📄 Dokument Upload</a>
            </div>
            <h1>📝 Quiz Fragen</h1>
            
            <div class="filter-buttons">
                <a href="/quiz" class="filter-btn {{ 'active' if not usage_filter else '' }}">Alle (Neueste)</a>
                <a href="/quiz?usage=CSA" class="filter-btn {{ 'active' if usage_filter == 'CSA' else '' }}">CSA</a>
                <a href="/quiz?usage=CIS-ITSM" class="filter-btn {{ 'active' if usage_filter == 'CIS-ITSM' else '' }}">CIS-ITSM</a>
                <a href="/quiz?usage=CAD" class="filter-btn {{ 'active' if usage_filter == 'CAD' else '' }}">CAD</a>
                <a href="/quiz?usage=CIS-APM" class="filter-btn {{ 'active' if usage_filter == 'CIS-APM' else '' }}">CIS-APM</a>
                <a href="/quiz?usage=CIS-CSM" class="filter-btn {{ 'active' if usage_filter == 'CIS-CSM' else '' }}">CIS-CSM</a>
                <a href="/quiz?usage=CIS-GRC" class="filter-btn {{ 'active' if usage_filter == 'CIS-GRC' else '' }}">CIS-GRC</a>
            </div>
            
            <div class="search-section">
                <form method="get" class="search-form">
                    {% if usage_filter %}<input type="hidden" name="usage" value="{{ usage_filter }}">{% endif %}
                    {% if supervised_filter %}<input type="hidden" name="supervised" value="{{ supervised_filter }}">{% endif %}
                    <div class="search-input-group">
                        <input type="text" name="search" placeholder="🔍 Frage durchsuchen..." value="{{ search_query }}" class="search-input">
                        <button type="submit" class="search-btn">Suchen</button>
                        {% if search_query %}
                        <a href="/quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if supervised_filter %}supervised={{ supervised_filter }}{% endif %}" class="clear-search-btn">✖️ Löschen</a>
                        {% endif %}
                    </div>
                </form>
            </div>
            
            <div class="stats-section">
                <div class="stats-info">
                    📊 <strong>{{ questions|length }}</strong> Fragen angezeigt | 
                    <strong>{{ total_supervised }}</strong> supervised | 
                    <strong>{{ total_unsupervised }}</strong> unsupervised
                    {% if cache_status %}
                    <br><small style="color: #28a745; font-weight: bold;">{{ cache_status }}</small>
                    {% endif %}
                </div>
                
                <div class="supervised-filter">
                    <strong>Filter nach Supervised:</strong>
                    <a href="{{ request.url_root }}quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if search_query %}search={{ search_query }}&{% endif %}page={{ page }}" 
                       class="filter-supervised {{ 'active' if not supervised_filter else '' }}">Alle</a>
                    <a href="{{ request.url_root }}quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if search_query %}search={{ search_query }}&{% endif %}page={{ page }}&supervised=true" 
                       class="filter-supervised {{ 'active' if supervised_filter == 'true' else '' }}">Nur Supervised</a>
                    <a href="{{ request.url_root }}quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if search_query %}search={{ search_query }}&{% endif %}page={{ page }}&supervised=false" 
                       class="filter-supervised {{ 'active' if supervised_filter == 'false' else '' }}">Nur Unsupervised</a>
                </div>
            </div>
            
            {% if usage_filter or page > 1 or search_query %}
            <div class="pagination">
                {% if page > 1 %}
                    <a href="/quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if supervised_filter %}supervised={{ supervised_filter }}&{% endif %}{% if search_query %}search={{ search_query }}&{% endif %}page={{ page - 1 }}" 
                       class="page-btn">← Vorherige</a>
                {% endif %}
                
                <span class="page-info">Seite {{ page }}</span>
                
                {% if has_next %}
                    <a href="/quiz?{% if usage_filter %}usage={{ usage_filter }}&{% endif %}{% if supervised_filter %}supervised={{ supervised_filter }}&{% endif %}{% if search_query %}search={{ search_query }}&{% endif %}page={{ page + 1 }}" 
                       class="page-btn">Nächste →</a>
                {% endif %}
            </div>
            {% endif %}
            
            <div class="question-count">
                {{ questions|length }} Fragen angezeigt{% if search_query %} (von {{ total_found if total_found is defined else 'allen' }} gefunden){% endif %}
                {% if search_query %}
                <br><small style="color: #666;">🔍 Suche nach: "{{ search_query }}"</small>
                {% endif %}
            </div>
            <div class="click-hint">💡 Klicke auf eine Frage um sie zu bearbeiten</div>
            
            {% for q in questions %}
            <div class="question-card" onclick="openEditForm('{{ q.id }}'); return false;">
                <div class="question-header">
                    <div class="question">🔍 {{ q.text }}</div>
                    <div>
                        {% if q.supervised %}
                        <span class="supervised-badge">📋 Supervised</span>
                        {% endif %}
                        <span class="status-badge {{ 'status-inactive' if q.inactive else 'status-active' }}">
                            {{ '🔴 Inactive' if q.inactive else '🟢 Active' }}
                        </span>
                    </div>
                </div>
                {% for a in q.answers %}
                <div class="answer{% if a.isCorrect %} correct{% endif %}">{{ a.text }}</div>
                {% endfor %}
                {% if q.explanation %}
                <div class="explanation">💡 {{ q.explanation }}</div>
                {% endif %}
                <div style="text-align: center; margin-top: 10px; font-size: 0.8rem; color: #666;">
                    📝 Klicken zum Bearbeiten | <a href="/edit-question/{{ q.id }}" target="_blank" style="color: #007bff; text-decoration: none;">🔗 Direkter Link</a>
                </div>
            </div>
            {% endfor %}
        </div>
    </body>
    </html>
    '''
    
    # Cache-Status für Frontend
    cache_status = ""
    if all_questions_cached is not None:
        if search_query or usage_filter or supervised_filter:
            cache_status = "🎯 Daten aus ALL-QUESTIONS Cache + client-seitiges Filtern (ultra-schnell)"
        else:
            cache_status = f"⚡ {'Redis' if REDIS_AVAILABLE else 'Memory'} Cache: ALL-QUESTIONS geladen (sehr schnell)"
    elif search_query and 'cached_questions' in locals() and cached_questions is not None:
        cache_status = f"🔍 {'Redis' if REDIS_AVAILABLE else 'Memory'} Cache: Gefilterte Suche (schnell)"
    elif search_query:
        cache_status = f"💽 Firestore: Text-Suche, wird in {'Redis' if REDIS_AVAILABLE else 'Memory'} gecacht"
    elif (usage_filter or supervised_filter) and 'cached_questions' in locals() and cached_questions is not None:
        cache_status = f"🔧 {'Redis' if REDIS_AVAILABLE else 'Memory'} Cache: Gefilterte Daten (schnell)"
    elif usage_filter or supervised_filter:
        cache_status = f"💽 Firestore: Filter, wird in {'Redis' if REDIS_AVAILABLE else 'Memory'} gecacht"
    
    return render_template_string(quiz_html, 
                                questions=questions, 
                                usage_filter=usage_filter,
                                supervised_filter=supervised_filter,
                                search_query=search_query,
                                page=page,
                                has_next=has_next,
                                total_supervised=total_supervised,
                                total_unsupervised=total_unsupervised,
                                total_found=len(filtered_questions) if search_query and 'filtered_questions' in locals() else None,
                                cache_status=cache_status,
                                request=request)

@app.route('/create-question', methods=['POST'])
def create_question():
    """AJAX Endpoint für DeepSeek Fragenerstellung"""
    try:
        data = request.get_json()
        context_text = data.get('context', '') or data.get('context_text', '')
        
        if not context_text:
            return jsonify({"error": "Kein Kontext bereitgestellt"}), 400
        
        # DeepSeek Fragenerstellung
        new_question = create_question_with_deepseek(context_text)
        
        # Question in Session speichern für das Edit-Formular
        session['generated_question'] = new_question
        
        return jsonify({
            "success": True,
            "question": new_question
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/new-question', methods=['GET', 'POST'])
def new_question():
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'save':
            # Frage in Datenbank speichern
            try:
                # Neue Daten aus dem Formular
                question_text = request.form.get('question_text', '').strip()
                supervised = request.form.get('supervised') == 'true'
                inactive = request.form.get('inactive') == 'true'
                
                # Usage als Array verarbeiten
                usage_string = request.form.get('usage', '').strip()
                if usage_string:
                    # Komma-getrennte Werte in Array umwandeln
                    usage = [u.strip() for u in usage_string.split(',') if u.strip()]
                else:
                    usage = ['General']
                
                # Antworten sammeln
                answers = []
                answer_count = 0
                while f'answer_{answer_count}' in request.form:
                    answer_text = request.form.get(f'answer_{answer_count}', '').strip()
                    is_correct = request.form.get(f'correct_{answer_count}') == 'on'
                    if answer_text:
                        answers.append({
                            'text': answer_text,
                            'isCorrect': is_correct
                        })
                    answer_count += 1
                
                # Explanation
                explanation = request.form.get('explanation', '').strip()
                
                # Daten speichern
                from datetime import datetime
                question_data = {
                    'text': question_text,
                    'usage': usage,
                    'supervised': supervised,
                    'inactive': inactive,
                    'answers': answers,
                    'explanation': explanation,
                    'createdAt': datetime.now().isoformat(),
                    'changed': 'Neue Frage erstellt mit DeepSeek'
                }
                
                db.collection('questions').add(question_data)
                success_message = "Frage erfolgreich erstellt und gespeichert!"
                
                # Cache invalidieren da neue Frage hinzugefügt wurde
                invalidate_related_caches()
                
                # Session löschen nach erfolgreichem Speichern
                session.pop('generated_question', None)
                
            except Exception as e:
                success_message = f"Fehler beim Speichern: {str(e)}"
        else:
            success_message = "Frage wurde verworfen."
            # Session löschen nach Verwerfen
            session.pop('generated_question', None)
    else:
        success_message = ""
    
    # Frage aus Session laden (von DeepSeek erstellt) oder aus URL-Parameter
    question = session.get('generated_question')
    
    if not question:
        # Fallback: Frage aus URL-Parameter laden
        question_json = request.args.get('question', '{}')
        try:
            question = json.loads(question_json)
        except:
            question = {
                "text": "",
                "usage": ["General"],
                "answers": [
                    {"text": "", "isCorrect": False},
                    {"text": "", "isCorrect": False},
                    {"text": "", "isCorrect": False},
                    {"text": "", "isCorrect": False}
                ],
                "explanation": "",
                "supervised": False,
                "inactive": False
            }

    new_question_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>Neue Frage erstellen</title>
        <style>
            body { background: #f5f5f5; font-family: Arial, sans-serif; margin: 20px; }
            .container { max-width: 800px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; }
            h1 { color: #333; text-align: center; }
            .form-group { margin-bottom: 15px; }
            label { font-weight: bold; display: block; margin-bottom: 5px; }
            input[type="text"], textarea { width: 100%; padding: 8px; border: 1px solid #ddd; border-radius: 4px; font-size: 14px; }
            textarea { height: 80px; }
            .answer-group { background: #f8f9fa; padding: 10px; margin: 5px 0; border-radius: 5px; border: 1px solid #ddd; }
            .answer-input { width: 85%; margin-right: 10px; }
            .correct-checkbox { margin-left: 10px; }
            .btn { background: #007bff; color: white; border: none; padding: 10px 20px; border-radius: 5px; cursor: pointer; margin: 5px; }
            .btn:hover { background: #0056b3; }
            .btn-success { background: #28a745; }
            .btn-danger { background: #dc3545; }
            .btn-warning { background: #ffc107; color: #333; }
            .success-message { background: #d4edda; color: #155724; padding: 10px; border-radius: 5px; margin-bottom: 15px; }
            .error-message { background: #f8d7da; color: #721c24; padding: 10px; border-radius: 5px; margin-bottom: 15px; }
            .info-section { background: #e3f2fd; border-radius: 8px; padding: 15px; margin: 20px 0; border: 1px solid #90caf9; }
            .usage-hint { background: #fff3e0; padding: 10px; border-radius: 5px; margin: 10px 0; border: 1px solid #ffcc02; font-size: 0.9rem; }
        </style>
        <script>
        function addAnswer() {
            const container = document.getElementById('answers-container');
            const answerCount = container.children.length;
            const newAnswer = document.createElement('div');
            newAnswer.className = 'answer-group';
            newAnswer.innerHTML = `
                <input type="text" name="answer_${answerCount}" placeholder="Antwort ${answerCount + 1}" class="answer-input">
                <label class="correct-checkbox">
                    <input type="checkbox" name="correct_${answerCount}"> Richtige Antwort
                </label>
                <button type="button" onclick="removeAnswer(this)" class="btn btn-danger">Entfernen</button>
            `;
            container.appendChild(newAnswer);
        }
        
        function removeAnswer(button) {
            button.parentElement.remove();
            updateAnswerIndices();
        }
        
        function updateAnswerIndices() {
            const answers = document.querySelectorAll('#answers-container .answer-group');
            answers.forEach((answer, index) => {
                const input = answer.querySelector('input[type="text"]');
                const checkbox = answer.querySelector('input[type="checkbox"]');
                input.name = `answer_${index}`;
                input.placeholder = `Antwort ${index + 1}`;
                checkbox.name = `correct_${index}`;
            });
        }
        
        function saveQuestion() {
            document.getElementById('action').value = 'save';
            document.getElementById('question-form').submit();
        }
        
        function discardQuestion() {
            document.getElementById('action').value = 'discard';
            document.getElementById('question-form').submit();
        }
        </script>
    </head>
    <body>
        <div class="container">
            <div style="text-align: center; margin-bottom: 20px;">
                <a href="/" style="color: #007bff; text-decoration: none;">🔍 Pinecone Search</a> | 
                <a href="/quiz" style="color: #007bff; text-decoration: none;">📝 Quiz Fragen</a> | 
                <a href="/upload-document" style="color: #007bff; text-decoration: none;">📄 Dokument Upload</a>
            </div>
            <h1>🤖 Neue Frage erstellen (DeepSeek)</h1>
            
            {% if success_message %}
                <div class="{% if 'erfolgreich' in success_message %}success-message{% else %}error-message{% endif %}">
                    {{ success_message }}
                    {% if 'erfolgreich' in success_message %}
                        <br><a href="/quiz" style="color: #155724; font-weight: bold;">→ Zur Quiz-Übersicht</a>
                    {% endif %}
                </div>
            {% endif %}
            
            <div class="info-section">
                <h3>ℹ️ Information</h3>
                <p>Diese Frage wurde automatisch von <strong>DeepSeek</strong> basierend auf Pinecone-Suchergebnissen erstellt. 
                Sie können die Frage bearbeiten, bevor Sie sie speichern oder verwerfen.</p>
            </div>
            
            <form method="post" id="question-form">
                <input type="hidden" name="action" id="action" value="">
                
                <div class="form-group">
                    <label for="question_text">Frage:</label>
                    <textarea name="question_text" id="question_text" required>{{ question.text }}</textarea>
                </div>
                
                <div class="form-group">
                    <label for="usage">Usage (Kategorien):</label>
                    <input type="text" name="usage" id="usage" value="{{ ', '.join(question.usage) }}" placeholder="z.B. CSA, CIS-ITSM, CAD">
                    <div class="usage-hint">
                        <strong>Verfügbare Kategorien:</strong> CSA, CIS-ITSM, CAD, CIS-APM, CIS-CSM, CIS-GRC<br>
                        <em>Mehrere Kategorien mit Komma trennen</em>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>
                        <input type="checkbox" name="supervised" value="true" {% if question.supervised %}checked{% endif %}>
                        Supervised (Überwacht)
                    </label>
                </div>
                
                <div class="form-group">
                    <label>
                        <input type="checkbox" name="inactive" value="true" {% if question.inactive %}checked{% endif %}>
                        Inactive (Inaktiv)
                    </label>
                </div>
                
                <div class="form-group">
                    <label>Antworten:</label>
                    <div id="answers-container">
                        {% for answer in question.answers %}
                        <div class="answer-group">
                            <input type="text" name="answer_{{ loop.index0 }}" value="{{ answer.text }}" placeholder="Antwort {{ loop.index }}" class="answer-input">
                            <label class="correct-checkbox">
                                <input type="checkbox" name="correct_{{ loop.index0 }}" {% if answer.isCorrect %}checked{% endif %}> Richtige Antwort
                            </label>
                            <button type="button" onclick="removeAnswer(this)" class="btn btn-danger">Entfernen</button>
                        </div>
                        {% endfor %}
                    </div>
                    <button type="button" onclick="addAnswer()" class="btn btn-success">Antwort hinzufügen</button>
                </div>
                
                <div class="form-group">
                    <label for="explanation">Erklärung (mit HTML-Tags):</label>
                    <textarea name="explanation" id="explanation" style="height: 120px;">{{ question.explanation }}</textarea>
                </div>
                
                <div style="text-align: center; margin-top: 30px;">
                    <button type="button" onclick="saveQuestion()" class="btn btn-success">💾 Frage speichern</button>
                    <button type="button" onclick="discardQuestion()" class="btn btn-danger">🗑️ Frage verwerfen</button>
                    <a href="/quiz" class="btn btn-warning">↩️ Zurück ohne Änderung</a>
                </div>
            </form>
        </div>
    </body>
    </html>
    '''
    
    return render_template_string(new_question_html, question=question, success_message=success_message)
def improve_question(question_id):
    """AJAX Endpoint für DeepSeek Verbesserung"""
    try:
        # Frage laden
        doc = db.collection('questions').document(question_id).get()
        if not doc.exists:
            return jsonify({"error": "Frage nicht gefunden"}), 404
        
        question = doc.to_dict()
        
        # Pinecone-Suche durchführen
        pinecone_results = []
        try:
            response = index.search(
                namespace="example-namespace",
                query={"inputs": {"text": question.get('text', '')}, "top_k": 5},
                fields=["category", "chunk_text"]
            )
            
            hits = []
            if hasattr(response, 'to_dict'):
                data = response.to_dict()
                hits = data.get('result', {}).get('hits', [])
            elif isinstance(response, dict):
                hits = response.get('result', {}).get('hits', [])
            
            for hit in hits:
                pinecone_results.append({
                    "chunk_text": hit.get("fields", {}).get("chunk_text", ""),
                    "category": hit.get("fields", {}).get("category", ""),
                    "score": hit.get("_score", 0),
                })
        except Exception as e:
            print(f"Pinecone Fehler: {e}")
        
        # DeepSeek Verbesserung (ehemals ChatGPT)
        improved_question = improve_question_with_deepseek(question, pinecone_results)
        
        return jsonify({
            "success": True,
            "improved_question": improved_question
        })
        
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/edit-question/<question_id>', methods=['GET', 'POST'])
def edit_question(question_id):
    print(f"🔧 EDIT-QUESTION ROUTE: Frage ID = {question_id}")
    
    if request.method == 'POST':
        # Frage aktualisieren
        try:
            # Neue Daten aus dem Formular
            question_text = request.form.get('question_text', '').strip()
            supervised = request.form.get('supervised') == 'true'
            inactive = request.form.get('inactive') == 'true'
            
            # Usage-Kategorien sammeln
            usage = request.form.getlist('usage')  # Mehrfachauswahl sammeln
            if not usage:  # Fallback falls keine Kategorie gewählt
                usage = ['General']
            
            # Antworten sammeln
            answers = []
            answer_count = 0
            while f'answer_{answer_count}' in request.form:
                answer_text = request.form.get(f'answer_{answer_count}', '').strip()
                is_correct = request.form.get(f'correct_{answer_count}') == 'on'
                if answer_text:  # Nur nicht-leere Antworten hinzufügen
                    answers.append({
                        'text': answer_text,
                        'isCorrect': is_correct
                    })
                answer_count += 1
            
            # Explanation und Changed
            explanation = request.form.get('explanation', '').strip()
            changed = request.form.get('changed', '').strip()
            
            # Daten aktualisieren
            update_data = {
                'text': question_text,
                'usage': usage,  # Usage-Array hinzufügen
                'supervised': supervised,
                'inactive': inactive,
                'answers': answers,
                'explanation': explanation,
                'changed': changed
            }
            
            db.collection('questions').document(question_id).update(update_data)
            
            # Cache invalidieren nach Update
            print("🔄 QUESTION UPDATE: Frage wurde erfolgreich aktualisiert, invalidiere Cache...")
            try:
                invalidate_related_caches()
                print("✅ CACHE INVALIDIERUNG: Cache wurde erfolgreich invalidiert")
            except Exception as cache_error:
                print(f"❌ CACHE INVALIDIERUNG FEHLER: {str(cache_error)}")
            
            success_message = "Frage erfolgreich aktualisiert!"
            
        except Exception as e:
            print(f"❌ UPDATE FEHLER: {str(e)}")
            success_message = f"Fehler beim Aktualisieren: {str(e)}"
    else:
        success_message = ""
    
    # Frage laden
    print(f"🔧 EDIT-QUESTION: Lade Frage aus Firestore...")
    doc = db.collection('questions').document(question_id).get()
    if not doc.exists:
        print(f"❌ EDIT-QUESTION: Frage {question_id} nicht gefunden!")
        return "Frage nicht gefunden", 404
    
    question = doc.to_dict()
    question['id'] = doc.id
    print(f"✅ EDIT-QUESTION: Frage geladen - {question.get('text', '')[:50]}...")
    
    # Pinecone-Suche durchführen
    pinecone_results = []
    try:
        response = index.search(
            namespace="example-namespace",
            query={"inputs": {"text": question.get('text', '')}, "top_k": 3},
            fields=["category", "chunk_text"]
        )
        
        hits = []
        if hasattr(response, 'to_dict'):
            data = response.to_dict()
            hits = data.get('result', {}).get('hits', [])
        elif isinstance(response, dict):
            hits = response.get('result', {}).get('hits', [])
        
        for hit in hits:
            pinecone_results.append({
                "chunk_text": hit.get("fields", {}).get("chunk_text", ""),
                "category": hit.get("fields", {}).get("category", ""),
                "score": hit.get("_score", 0),
            })
    except Exception as e:
        pinecone_results.append({"chunk_text": f"Fehler bei Pinecone: {e}", "category": "", "score": 0})
    
    print(f"🔧 EDIT-QUESTION: Rendering HTML Template...")
    
    edit_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>Frage bearbeiten</title>
        <style>
            body { background: #f5f5f5; font-family: Arial, sans-serif; margin: 20px; }
            .container { max-width: 800px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; }
            h1 { color: #333; text-align: center; }
            .form-group { margin-bottom: 15px; }
            label { font-weight: bold; display: block; margin-bottom: 5px; }
            input[type="text"], textarea { width: 100%%; padding: 8px; border: 1px solid #ddd; border-radius: 4px; font-size: 14px; }
            textarea { height: 80px; }
            .answer-group { background: #f8f9fa; padding: 10px; margin: 5px 0; border-radius: 5px; border: 1px solid #ddd; }
            .answer-input { width: 85%%; margin-right: 10px; }
            .correct-checkbox { margin-left: 10px; }
            .btn { background: #007bff; color: white; border: none; padding: 10px 20px; border-radius: 5px; cursor: pointer; margin: 5px; }
            .btn:hover { background: #0056b3; }
            .btn-success { background: #28a745; }
            .btn-danger { background: #dc3545; }
            .pinecone-section { margin-top: 30px; padding: 20px; background: #e9ecef; border-radius: 8px; }
            .pinecone-result { background: white; padding: 15px; margin: 10px 0; border-radius: 5px; border-left: 4px solid #007bff; }
            .pinecone-score { color: #666; font-size: 0.9em; }
            .success-message { background: #d4edda; color: #155724; padding: 10px; border-radius: 5px; margin-bottom: 15px; }
            .error-message { background: #f8d7da; color: #721c24; padding: 10px; border-radius: 5px; margin-bottom: 15px; }
            .improve-section { background: #e3f2fd; border-radius: 8px; padding: 15px; margin: 20px 0; border: 1px solid #90caf9; }
            .improve-btn { background: #ff9800; color: white; border: none; padding: 12px 24px; border-radius: 5px; cursor: pointer; margin: 10px 5px; font-weight: bold; }
            .improve-btn:hover { background: #f57c00; }
            .improve-btn:disabled { background: #ccc; cursor: not-allowed; }
            .loading { display: none; color: #ff9800; font-style: italic; }
            .changed-field { background: #fff3e0; padding: 10px; border-radius: 5px; margin: 10px 0; border: 1px solid #ffcc02; }
        </style>
        </style>
        <script>
        function addAnswer() {
            const container = document.getElementById('answers-container');
            const answerCount = container.children.length;
            const newAnswer = document.createElement('div');
            newAnswer.className = 'answer-group';
            newAnswer.innerHTML = `
                <input type="text" name="answer_${answerCount}" placeholder="Antwort ${answerCount + 1}" class="answer-input">
                <label class="correct-checkbox">
                    <input type="checkbox" name="correct_${answerCount}"> Richtige Antwort
                </label>
                <button type="button" onclick="removeAnswer(this)" class="btn btn-danger">Entfernen</button>
            `;
            container.appendChild(newAnswer);
        }
        
        function removeAnswer(button) {
            button.parentElement.remove();
            updateAnswerIndices();
        }
        
        function updateAnswerIndices() {
            const answers = document.querySelectorAll('#answers-container .answer-group');
            answers.forEach((answer, index) => {
                const input = answer.querySelector('input[type="text"]');
                const checkbox = answer.querySelector('input[type="checkbox"]');
                input.name = `answer_${index}`;
                input.placeholder = `Antwort ${index + 1}`;
                checkbox.name = `correct_${index}`;
            });
        }
        
        function improveWithChatGPT() {
            const improveBtn = document.getElementById('improve-btn');
            const loading = document.getElementById('loading');
            
            // Button deaktivieren und Loading anzeigen
            improveBtn.disabled = true;
            loading.style.display = 'block';
            
            // AJAX Request
            fetch('/improve-question/{{ question.id }}', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
            })
            .then(response => response.json())
            .then(data => {
                if (data.success) {
                    // Formular mit verbesserten Daten füllen
                    const improved = data.improved_question;
                    
                    // Frage aktualisieren
                    document.getElementById('question_text').value = improved.text;
                    
                    // Usage-Checkboxen aktualisieren
                    const usageCheckboxes = document.querySelectorAll('input[name="usage"]');
                    usageCheckboxes.forEach(checkbox => {
                        checkbox.checked = improved.usage && improved.usage.includes(checkbox.value);
                    });
                    
                    // Erklärung aktualisieren
                    document.getElementById('explanation').value = improved.explanation;
                    
                    // Changed Feld aktualisieren
                    document.getElementById('changed').value = improved.changed;
                    
                    // Antworten aktualisieren
                    const container = document.getElementById('answers-container');
                    container.innerHTML = '';
                    
                    improved.answers.forEach((answer, index) => {
                        const answerDiv = document.createElement('div');
                        answerDiv.className = 'answer-group';
                        answerDiv.innerHTML = `
                            <input type="text" name="answer_${index}" value="${answer.text}" placeholder="Antwort ${index + 1}" class="answer-input">
                            <label class="correct-checkbox">
                                <input type="checkbox" name="correct_${index}" ${answer.isCorrect ? 'checked' : ''}> Richtige Antwort
                            </label>
                            <button type="button" onclick="removeAnswer(this)" class="btn btn-danger">Entfernen</button>
                        `;
                        container.appendChild(answerDiv);
                    });
                    
                    alert('Frage wurde mit DeepSeek verbessert! Änderungen: ' + improved.changed);
                } else {
                    alert('Fehler: ' + data.error);
                }
            })
            .catch(error => {
                alert('Fehler bei der Verbesserung: ' + error);
            })
            .finally(() => {
                // Button wieder aktivieren und Loading ausblenden
                improveBtn.disabled = false;
                loading.style.display = 'none';
            });
        }
        </script>
    </head>
    <body>
        <div class="container">
            <div style="text-align: center; margin-bottom: 20px;">
                <a href="/" style="color: #007bff; text-decoration: none;">🔍 Pinecone Search</a> | 
                <a href="/quiz" style="color: #007bff; text-decoration: none;">📝 Quiz Fragen</a> | 
                <a href="/upload-document" style="color: #007bff; text-decoration: none;">📄 Dokument Upload</a>
            </div>
            <h1>Frage bearbeiten</h1>
            
            {% if success_message %}
                <div class="{% if 'erfolgreich' in success_message %}success-message{% else %}error-message{% endif %}">
                    {{ success_message }}
                </div>
            {% endif %}
            
            <div class="improve-section">
                <h3>🤖 DeepSeek Verbesserung</h3>
                <p>Lasse DeepSeek die Frage basierend auf den Pinecone-Suchergebnissen verbessern:</p>
                <button type="button" id="improve-btn" onclick="improveWithChatGPT()" class="improve-btn">
                    🚀 Mit DeepSeek verbessern
                </button>
                <div id="loading" class="loading">🔄 DeepSeek analysiert die Frage...</div>
            </div>
            
            <form method="post">
                <div class="form-group">
                    <label for="question_text">Frage:</label>
                    <textarea name="question_text" id="question_text" required>{{ question.text }}</textarea>
                </div>
                
                <div class="form-group">
                    <label for="usage">Usage (Kategorien):</label>
                    <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; padding: 10px; background: #f8f9fa; border-radius: 5px;">
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CSA" {% if question.usage and 'CSA' in question.usage %}checked{% endif %}> CSA
                        </label>
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CIS-ITSM" {% if question.usage and 'CIS-ITSM' in question.usage %}checked{% endif %}> CIS-ITSM
                        </label>
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CAD" {% if question.usage and 'CAD' in question.usage %}checked{% endif %}> CAD
                        </label>
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CIS-APM" {% if question.usage and 'CIS-APM' in question.usage %}checked{% endif %}> CIS-APM
                        </label>
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CIS-CSM" {% if question.usage and 'CIS-CSM' in question.usage %}checked{% endif %}> CIS-CSM
                        </label>
                        <label style="font-weight: normal;">
                            <input type="checkbox" name="usage" value="CIS-GRC" {% if question.usage and 'CIS-GRC' in question.usage %}checked{% endif %}> CIS-GRC
                        </label>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>
                        <input type="checkbox" name="supervised" value="true" {% if question.supervised %}checked{% endif %}>
                        Supervised (Überwacht)
                    </label>
                </div>
                
                <div class="form-group">
                    <label>
                        <input type="checkbox" name="inactive" value="true" {% if question.inactive %}checked{% endif %}>
                        Inactive (Inaktiv)
                    </label>
                </div>
                
                <div class="form-group">
                    <label>Antworten:</label>
                    <div id="answers-container">
                        {% for answer in question.answers %}
                        <div class="answer-group">
                            <input type="text" name="answer_{{ loop.index0 }}" value="{{ answer.text }}" placeholder="Antwort {{ loop.index }}" class="answer-input">
                            <label class="correct-checkbox">
                                <input type="checkbox" name="correct_{{ loop.index0 }}" {% if answer.isCorrect %}checked{% endif %}> Richtige Antwort
                            </label>
                            <button type="button" onclick="removeAnswer(this)" class="btn btn-danger">Entfernen</button>
                        </div>
                        {% endfor %}
                    </div>
                    <button type="button" onclick="addAnswer()" class="btn btn-success">Antwort hinzufügen</button>
                </div>
                
                <div class="form-group">
                    <label for="explanation">Erklärung:</label>
                    <textarea name="explanation" id="explanation">{{ question.explanation or '' }}</textarea>
                </div>
                
                <div class="form-group">
                    <label for="changed">Änderungen (DeepSeek):</label>
                    <div class="changed-field">
                        <input type="text" name="changed" id="changed" value="{{ question.changed or '' }}" placeholder="Beschreibung der Änderungen durch DeepSeek">
                    </div>
                </div>
                
                <button type="submit" class="btn">Speichern</button>
                <button type="button" onclick="window.close()" class="btn">Schließen</button>
            </form>
            
            <div class="pinecone-section">
                <h3>🔍 Pinecone Suchergebnisse für diese Frage:</h3>
                {% for result in pinecone_results %}
                <div class="pinecone-result">
                    <div>{{ result.chunk_text }}</div>
                    <div class="pinecone-score">Kategorie: {{ result.category }} | Score: {{ "%.3f"|format(result.score) }}</div>
                </div>
                {% endfor %}
            </div>
        </div>
    </body>
    </html>
    '''
    
    try:
        result = render_template_string(edit_html, question=question, pinecone_results=pinecone_results, success_message=success_message)
        print(f"✅ EDIT-QUESTION: Template erfolgreich gerendert - {len(result)} Zeichen")
        return result
    except Exception as e:
        print(f"❌ EDIT-QUESTION TEMPLATE ERROR: {e}")
        return f"Template-Fehler: {str(e)}", 500

@app.route('/improve-question/<question_id>', methods=['POST'])
def improve_question(question_id):
    """DeepSeek Verbesserung für eine spezifische Frage"""
    try:
        print(f"🤖 IMPROVE-QUESTION ROUTE: Frage ID = {question_id}")
        
        # Frage aus Firestore laden
        doc_ref = db.collection('questions').document(question_id)
        doc = doc_ref.get()
        
        if not doc.exists:
            return jsonify({"error": "Frage nicht gefunden"}), 404
        
        question = doc.to_dict()
        question['id'] = doc.id
        
        print(f"✅ FRAGE GELADEN: {question.get('text', '')[:50]}...")
        
        # Mock Pinecone-Ergebnisse für DeepSeek (da wir den Kontext bereits haben)
        pinecone_results = [{
            'fields': {
                'chunk_text': f"Context for question improvement: {question.get('text', '')} - This question belongs to usage categories: {question.get('usage', [])}",
                'category': question.get('usage', ['General'])[0] if question.get('usage') else 'General'
            },
            '_score': 0.95
        }]
        
        # DeepSeek Verbesserung aufrufen
        print("🤖 STARTE DEEPSEEK VERBESSERUNG...")
        improved_question = improve_question_with_deepseek(question, pinecone_results)
        
        print(f"✅ DEEPSEEK VERBESSERUNG ABGESCHLOSSEN")
        
        return jsonify({
            "success": True,
            "improved_question": improved_question,
            "original_question": question
        })
        
    except Exception as e:
        print(f"❌ IMPROVE-QUESTION ERROR: {e}")
        return jsonify({"error": str(e)}), 500

@app.route('/upload-document', methods=['GET', 'POST'])
def upload_document():
    if request.method == 'POST':
        try:
            # Daten aus dem Formular extrahieren
            document_text = request.form.get('document_text', '').strip()
            document_title = request.form.get('document_title', '').strip()
            document_usage = request.form.get('document_usage', '').strip()
            chunk_size = int(request.form.get('chunk_size', 500))
            
            if not document_text or not document_title:
                return render_template_string(upload_html, error_message="Titel und Text sind erforderlich!")
            
            # Text in Chunks aufteilen
            chunks = split_text_into_chunks(document_text, chunk_size)
            
            # Jeden Chunk in Pinecone hochladen (basierend auf app.py Methode)
            uploaded_count = 0
            for i, chunk in enumerate(chunks):
                chunk_id = str(uuid.uuid4())
                
                # Record erstellen wie in app.py
                record = {
                    "_id": chunk_id,
                    "chunk_text": chunk,
                    "category": document_usage or 'General',
                    "title": document_title,
                    "chunk_index": i,
                    "total_chunks": len(chunks),
                    "source": "document_upload"
                }
                
                # In Pinecone hochladen (verwende upsert_records wie in app.py)
                try:
                    index.upsert_records(namespace="example-namespace", records=[record])
                    uploaded_count += 1
                except Exception as e:
                    print(f"Fehler beim Hochladen von Chunk {i}: {e}")
                    continue
            
            success_message = f"Dokument erfolgreich hochgeladen! {uploaded_count} von {len(chunks)} Chunks wurden in Pinecone gespeichert."
            return render_template_string(upload_html, success_message=success_message)
            
        except Exception as e:
            error_message = f"Fehler beim Hochladen: {str(e)}"
            return render_template_string(upload_html, error_message=error_message)
    
    return render_template_string(upload_html)

def split_text_into_chunks(text, chunk_size=500, overlap=50):
    """Teilt Text in überlappende Chunks auf"""
    chunks = []
    words = text.split()
    
    for i in range(0, len(words), chunk_size - overlap):
        chunk_words = words[i:i + chunk_size]
        chunk = ' '.join(chunk_words)
        if chunk.strip():
            chunks.append(chunk)
        
        # Stoppe wenn wir am Ende sind
        if i + chunk_size >= len(words):
            break
    
    return chunks

upload_html = '''
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Dokument Upload - Pinecone</title>
    <style>
        body {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            margin: 0;
            padding: 20px;
        }
        .container {
            background: white;
            border-radius: 20px;
            box-shadow: 0 20px 40px rgba(0,0,0,0.1);
            padding: 40px;
            max-width: 800px;
            width: 100%;
            margin: 40px auto;
        }
        h1 {
            color: #333;
            text-align: center;
            font-size: 2.2rem;
            margin-bottom: 30px;
            background: linear-gradient(135deg, #667eea, #764ba2);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        .nav {
            text-align: center;
            margin-bottom: 30px;
        }
        .nav a {
            color: #667eea;
            text-decoration: none;
            font-weight: 600;
            margin: 0 12px;
            font-size: 1.1rem;
        }
        .nav a:hover {
            text-decoration: underline;
        }
        .form-group {
            margin-bottom: 20px;
        }
        label {
            display: block;
            margin-bottom: 8px;
            font-weight: 600;
            color: #333;
        }
        input, textarea, select {
            width: 100%;
            padding: 12px 16px;
            border: 2px solid #e1e5e9;
            border-radius: 10px;
            font-size: 1rem;
            box-sizing: border-box;
            transition: all 0.3s ease;
        }
        input:focus, textarea:focus, select:focus {
            border-color: #667eea;
            box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
            outline: none;
        }
        textarea {
            min-height: 200px;
            resize: vertical;
        }
        input[type="number"] {
            width: 200px;
        }
        button {
            background: linear-gradient(135deg, #667eea, #764ba2);
            color: white;
            border: none;
            padding: 14px 30px;
            border-radius: 10px;
            font-size: 1.1rem;
            font-weight: 600;
            cursor: pointer;
            margin-right: 15px;
            transition: all 0.3s ease;
        }
        button:hover {
            transform: translateY(-2px);
            box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
        }
        .btn-secondary {
            background: #6c757d;
            text-decoration: none;
            display: inline-block;
            color: white;
        }
        .btn-secondary:hover {
            background: #545b62;
        }
        .message {
            padding: 15px;
            margin-bottom: 20px;
            border-radius: 10px;
            text-align: center;
            font-weight: 600;
        }
        .success {
            background-color: #d4edda;
            color: #155724;
            border: 1px solid #c3e6cb;
        }
        .error {
            background-color: #f8d7da;
            color: #721c24;
            border: 1px solid #f5c6cb;
        }
        .info {
            background-color: #e2e3e5;
            color: #383d41;
            border: 1px solid #d6d8db;
            margin-bottom: 20px;
            padding: 15px;
            border-radius: 10px;
        }
        small {
            color: #666;
            font-size: 0.9rem;
            margin-top: 5px;
            display: block;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="nav">
            <a href="/">🔍 Pinecone Search</a> | 
            <a href="/quiz">📝 Quiz Fragen</a> | 
            <a href="/upload-document">📄 Dokument Upload</a>
        </div>
        
        <h1>📄 Dokument in Pinecone hochladen</h1>
        
        <div class="info">
            <strong>Info:</strong> Hier können Sie Dokumente in Pinecone hochladen. Der Text wird automatisch in Chunks aufgeteilt und indexiert.
        </div>
        
        {% if success_message %}
        <div class="message success">
            {{ success_message }}
        </div>
        {% endif %}
        
        {% if error_message %}
        <div class="message error">
            {{ error_message }}
        </div>
        {% endif %}
        
        <form method="POST">
            <div class="form-group">
                <label for="document_title">Dokumenttitel <span style="color:#764ba2;">*</span></label>
                <input type="text" id="document_title" name="document_title" required 
                       placeholder="z.B. ServiceNow CAD Handbuch Kapitel 5">
            </div>
            
            <div class="form-group">
                <label for="document_usage">Usage/Kategorie</label>
                <select id="document_usage" name="document_usage">
                    <option value="">-- Bitte wählen --</option>
                    <option value="CSA">CSA</option>
                    <option value="CIS-ITSM">CIS-ITSM</option>
                    <option value="CAD">CAD</option>
                    <option value="CIS-APM">CIS-APM</option>
                    <option value="CIS-CSM">CIS-CSM</option>
                    <option value="CIS-GRC">CIS-GRC</option>
                    <option value="General">General</option>
                    <option value="Documentation">Documentation</option>
                </select>
            </div>
            
            <div class="form-group">
                <label for="chunk_size">Chunk-Größe (Wörter)</label>
                <input type="number" id="chunk_size" name="chunk_size" value="500" min="100" max="2000">
                <small>Empfohlen: 300-800 Wörter pro Chunk</small>
            </div>
            
            <div class="form-group">
                <label for="document_text">Dokumenttext <span style="color:#764ba2;">*</span></label>
                <textarea id="document_text" name="document_text" required 
                          placeholder="Fügen Sie hier den Inhalt Ihres Dokuments ein..."></textarea>
            </div>
            
            <div class="form-group">
                <button type="submit">Dokument hochladen</button>
                <a href="/quiz" class="btn-secondary">Zurück zum Quiz</a>
            </div>
        </form>
    </div>
</body>
</html>
'''

if __name__ == '__main__':
    app.run(debug=True, port=5001)
