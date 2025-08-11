from flask import Flask, request, render_template_string, redirect, url_for, jsonify
from pinecone import Pinecone
import json
from firebase_admin import credentials, firestore
import firebase_admin
import uuid
import random

app = Flask(__name__)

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
            
            # Kopieren-Button
            if all_texts:
                combined_text = "\n\n---\n\n".join(all_texts)
                html += f'''
                <div class="copy-section">
                    <button onclick="copyAllTexts()" class="copy-btn">📋 Alle Texte kopieren ({len(all_texts)} Dokumente)</button>
                    <div id="copy-status" class="copy-status"></div>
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

# --- Neue Menüleiste als HTML-Block ---
MENU_HTML = '''
<div class="menu-bar">
    <a href="/">Pinecone Search</a>
    <a href="/quiz">Quiz Fragen</a>
    <a href="/pinecone-upload">Pinecone Upload</a>
    <a href="/firebase-upload">Firebase Upload</a>
</div>
'''

# --- CSS für Menüleiste ---
MENU_CSS = '''
<style>
.menu-bar {
    display: flex;
    gap: 24px;
    justify-content: center;
    align-items: center;
    background: #f1f5f9;
    padding: 18px 0 10px 0;
    border-radius: 16px;
    margin-bottom: 32px;
    box-shadow: 0 2px 8px rgba(102,126,234,0.06);
}
.menu-bar a {
    color: #333;
    text-decoration: none;
    font-weight: 600;
    font-size: 1.08rem;
    padding: 6px 18px;
    border-radius: 8px;
    transition: background 0.2s, color 0.2s;
}
.menu-bar a:hover {
    background: #e0e7ff;
    color: #3730a3;
}
</style>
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
        
        .raw-json {
            margin-top: 20px;
        }
        
        .raw-json h3 {
            color: #333;
            margin-bottom: 10px;
        }
        
        .raw-json pre {
            background: #2d3748;
            color: #e2e8f0;
            padding: 20px;
            border-radius: 8px;
            overflow-x: auto;
            font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
            font-size: 14px;
            line-height: 1.5;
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
        }

        .copy-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
        }

        .copy-status {
            margin-top: 10px;
            font-size: 14px;
            color: #38a169;
        }
        
        @media (max-width: 480px) {
            .container {
                padding: 20px;
            }
            
            h1 {
                font-size: 2rem;
            }
            
            .input-group {
                flex-direction: column;
            }
            
            button {
                width: 100%;
            }
            
            .result-header {
                flex-direction: column;
                gap: 10px;
                align-items: flex-start;
            }
            
            .result-footer {
                flex-direction: column;
                gap: 6px;
                align-items: flex-start;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="nav">
            <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a>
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

# --- In allen Templates die alte Nav durch das Menü ersetzen ---
# Pinecone Search
HTML = HTML.replace('<div class="nav">\n            <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a>\n        </div>', MENU_CSS + MENU_HTML)

@app.route('/', methods=['GET', 'POST'])
def search():
    results = None
    top_k = 2
    if request.method == 'POST':
        user_query = request.form['query']
        try:
            # top_k aus dem Formular holen
            top_k = int(request.form.get('top_k', 2))
        except Exception:
            top_k = 2
        try:
            response = index.search(
                namespace="example-namespace",
                query={"inputs": {"text": user_query}, "top_k": top_k},
                fields=["category", "chunk_text"]
            )
            # Format response into user-friendly HTML
            if response:
                results = format_results(response)
            else:
                results = "No results found"
        except Exception as e:
            results = f"Error: {e}"
    return render_template_string(HTML, results=results, top_k=top_k)

@app.route('/quiz', methods=['GET', 'POST'])
def quiz():
    # Einfach die neuesten 10 Fragen laden
    docs = db.collection("questions").order_by('createdAt', direction=firestore.Query.DESCENDING).limit(10).stream()
    questions = []
    for doc in docs:
        q = doc.to_dict()
        q['id'] = doc.id
        questions.append(q)

    quiz_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>Quiz Fragen</title>
        <style>
            body { background: #f5f5f5; font-family: Arial, sans-serif; margin: 20px; }
            .container { max-width: 800px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; }
            h1 { color: #333; text-align: center; }
            .nav { text-align: center; margin-bottom: 20px; }
            .nav a { color: #007bff; text-decoration: none; margin: 0 10px; }
            .question-card { background: #f8f9fa; border-radius: 8px; padding: 20px; margin-bottom: 20px; border: 1px solid #ddd; }
            .question { font-size: 1.1rem; font-weight: bold; margin-bottom: 10px; }
            .answer { background: white; padding: 8px 12px; margin: 5px 0; border-radius: 5px; border: 1px solid #eee; }
            .answer.correct { background: #d4edda; border-color: #c3e6cb; }
            .explanation { background: #e9ecef; padding: 10px; margin-top: 10px; border-radius: 5px; font-size: 0.9rem; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="nav">
                <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a>
            </div>
            <h1>📝 Quiz Fragen (Neueste 10)</h1>
            
            {% for q in questions %}
            <div class="question-card">
                <div class="question">{{ q.text }}</div>
                {% for a in q.answers %}
                <div class="answer{% if a.isCorrect %} correct{% endif %}">{{ a.text }}</div>
                {% endfor %}
                {% if q.explanation %}
                <div class="explanation">{{ q.explanation }}</div>
                {% endif %}
            </div>
            {% endfor %}
        </div>
    </body>
    </html>
    '''
    
    return render_template_string(quiz_html, questions=questions)

    quiz_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>ServiceNow Quiz Fragen</title>
        <style>
            body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin:0; }
            .container { background: white; border-radius: 20px; box-shadow: 0 20px 40px rgba(0,0,0,0.1); padding: 40px; max-width: 1100px; width: 100%; margin: 40px auto; }
            h1 { text-align: center; font-size: 2.2rem; margin-bottom: 30px; background: linear-gradient(135deg, #667eea, #764ba2); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; }
            .nav { text-align: center; margin-bottom: 30px; }
            .nav a { color: #667eea; text-decoration: none; font-weight: 600; margin: 0 12px; font-size: 1.1rem; }
            .load-bar { display: flex; gap: 12px; justify-content: center; margin-bottom: 18px; }
            .load-bar button, .load-bar select { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 8px 22px; border-radius: 8px; font-size: 1rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; }
            .load-bar button.selected { background: #764ba2; color: #fff; }
            .load-bar button:hover, .load-bar select:hover { box-shadow: 0 4px 12px rgba(102, 126, 234, 0.15); }
            .load-bar select { color: #222; background: #e0e7ff; font-weight: 500; padding: 8px 14px; border-radius: 8px; border: 1.5px solid #e1e5e9; margin-right: 8px; }
            .pagination-bar { display: flex; gap: 12px; justify-content: center; margin-bottom: 18px; align-items: center; }
            .pagination-bar button { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 8px 18px; border-radius: 8px; font-size: 1rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; }
            .pagination-bar button:disabled { background: #e0e7ff; color: #aaa; cursor: not-allowed; }
            .pagination-bar .page-info { font-size: 1.05rem; color: #764ba2; font-weight: 600; }
            .filter-bar { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 28px; justify-content: center; }
            .filter-bar select, .filter-bar input[type="text"] { padding: 8px 14px; border-radius: 8px; border: 1.5px solid #e1e5e9; font-size: 1rem; }
            .filter-bar button { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 8px 22px; border-radius: 8px; font-size: 1rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; }
            .filter-bar button:hover { box-shadow: 0 4px 12px rgba(102, 126, 234, 0.15); }
            .quiz-list { display: flex; flex-direction: column; gap: 28px; }
            .quiz-card-row { display: flex; gap: 24px; align-items: flex-start; }
            .quiz-card { background: #f8f9fa; border-radius: 14px; box-shadow: 0 2px 10px rgba(0,0,0,0.04); padding: 28px 28px 18px 28px; border: 1px solid #e1e5e9; flex: 2; min-width: 0; }
            .question { font-size: 1.2rem; color: #22223b; font-weight: 600; margin-bottom: 12px; }
            .meta { color: #64748b; font-size: 0.98rem; margin-bottom: 10px; }
            .answers { margin: 0 0 10px 0; padding: 0; list-style: none; }
            .answer { background: #fff; border-radius: 8px; padding: 10px 16px; margin-bottom: 8px; border: 1px solid #e1e5e9; font-size: 1rem; color: #22223b; display: flex; align-items: center; }
            .answer.correct { background: #e0ffe0; border-color: #38a169; color: #276749; font-weight: 600; }
            .explanation { background: #f1f5f9; border-left: 4px solid #667eea; border-radius: 8px; padding: 12px 16px; margin-top: 10px; color: #374151; font-size: 0.98rem; }
            .qid { color: #a0aec0; font-size: 12px; font-family: monospace; margin-top: 8px; }
            .pinecone-results { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 12px; }
            .pinecone-title { font-size: 1.05rem; color: #764ba2; font-weight: 600; margin-bottom: 8px; }
            .pinecone-card { background: #fff; border-radius: 10px; box-shadow: 0 1px 4px rgba(102,126,234,0.07); border: 1px solid #e1e5e9; padding: 14px 16px; margin-bottom: 4px; }
            .pinecone-chunk { font-size: 1rem; color: #22223b; margin-bottom: 6px; }
            .pinecone-meta { color: #64748b; font-size: 0.95rem; }
            .pinecone-btn { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 8px 18px; border-radius: 8px; font-size: 1rem; font-weight: 600; cursor: pointer; margin-top: 10px; transition: all 0.3s ease; }
            .pinecone-btn:hover { box-shadow: 0 4px 12px rgba(102, 126, 234, 0.15); }
            .copy-section { margin-bottom: 15px; text-align: center; }
            .copy-btn { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 8px 16px; border-radius: 8px; font-size: 0.9rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; white-space: nowrap; }
            .copy-btn:hover { transform: translateY(-1px); box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3); }
            .copy-status { margin-top: 8px; font-size: 0.85rem; color: #38a169; }
        </style>
        <script>
        function setLoadMode(mode) {
            var url = new URL(window.location.href);
            url.searchParams.set('load_mode', mode);
            if (mode !== 'usage') url.searchParams.delete('usage_select');
            url.searchParams.set('page', 1);
            url.searchParams.delete('category');
            url.searchParams.delete('level');
            url.searchParams.delete('usage');
            url.searchParams.delete('supervised');
            url.searchParams.delete('query');
            window.location.href = url.toString();
        }
        function setUsageMode(usage) {
            if (!usage) return;
            var url = new URL(window.location.href);
            url.searchParams.set('load_mode', 'usage');
            url.searchParams.set('usage_select', usage);
            url.searchParams.set('page', 1);
            url.searchParams.delete('category');
            url.searchParams.delete('level');
            url.searchParams.delete('usage');
            url.searchParams.delete('supervised');
            url.searchParams.delete('query');
            window.location.href = url.toString();
        }
        function pineconeSearch(qid, text) {
            var btn = document.getElementById('pinecone-btn-' + qid);
            var resultsDiv = document.getElementById('pinecone-results-' + qid);
            btn.disabled = true;
            btn.innerText = 'Suche...';
            fetch('/pinecone-search', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: text })
            })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                var html = '<div class="pinecone-title">🔎 Pinecone Top 2</div>';
                var allTexts = data.map(function(pc) { return pc.chunk_text; }).filter(function(text) { return text; });
                if (allTexts.length > 0) {
                    var combinedText = allTexts.join('\\n\\n---\\n\\n');
                    html += '<div class="copy-section"><button onclick="copyPineconeTexts(\'' + combinedText.replace(/'/g, "\\'") + '\', \'' + qid + '\')" class="copy-btn">📋 Alle Texte kopieren (' + allTexts.length + ' Dokumente)</button><div id="copy-status-' + qid + '" class="copy-status"></div></div>';
                }
                for (var i = 0; i < data.length; i++) {
                    var pc = data[i];
                    html += '<div class="pinecone-card"><div class="pinecone-chunk">' + pc.chunk_text + '</div><div class="pinecone-meta">Kategorie: <b>' + pc.category + '</b> | Score: ' + pc.score.toFixed(3) + '</div></div>';
                }
                resultsDiv.innerHTML = html;
                btn.style.display = 'none';
            })
            .catch(function(e) {
                resultsDiv.innerHTML = '<div class="pinecone-card">Fehler bei Pinecone: ' + e + '</div>';
                btn.disabled = false;
                btn.innerText = 'Pinecone-Suche';
            });
        }
        function copyPineconeTexts(text, qid) {
            navigator.clipboard.writeText(text).then(function() {
                var status = document.getElementById('copy-status-' + qid);
                status.textContent = '✅ Kopiert!';
                status.style.color = '#38a169';
                setTimeout(function() {
                    status.textContent = '';
                }, 2000);
            }).catch(function(err) {
                var status = document.getElementById('copy-status-' + qid);
                status.textContent = '❌ Fehler beim Kopieren';
                status.style.color = '#c53030';
            });
        }
        </script>
    </head>
    <body>
        <div class="container">
            ''' + MENU_CSS + MENU_HTML + '''
            <h1>📝 ServiceNow Quiz Fragen</h1>
            <div class="load-bar">
                <button type="button" onclick="setLoadMode('latest')" class="{{'selected' if load_mode == 'latest' else ''}}">20 Neueste</button>
                <button type="button" onclick="setLoadMode('all')" class="{{'selected' if load_mode == 'all' else ''}}">Alle Fragen laden</button>
                <button type="button" onclick="setUsageMode('CSA')" class="{{'selected' if load_mode == 'usage' and usage_select == 'CSA' else ''}}">CSA</button>
                <button type="button" onclick="setUsageMode('CIS-ITSM')" class="{{'selected' if load_mode == 'usage' and usage_select == 'CIS-ITSM' else ''}}">CIS-ITSM</button>
                <button type="button" onclick="setUsageMode('CAD')" class="{{'selected' if load_mode == 'usage' and usage_select == 'CAD' else ''}}">CAD</button>
                <button type="button" onclick="setUsageMode('CIS-APM')" class="{{'selected' if load_mode == 'usage' and usage_select == 'CIS-APM' else ''}}">CIS-APM</button>
                <button type="button" onclick="setUsageMode('CIS-GRC')" class="{{'selected' if load_mode == 'usage' and usage_select == 'CIS-GRC' else ''}}">CIS-GRC</button>
            </div>
            <div class="pagination-bar">
                <form method="get" style="display:inline;">
                    <input type="hidden" name="load_mode" value="{{ load_mode }}">
                    <input type="hidden" name="usage_select" value="{{ usage_select }}">
                    <input type="hidden" name="page" value="{{ page - 1 }}">
                    <button type="submit" {% if not has_prev %}disabled{% endif %}>Vorherige Seite</button>
                </form>
                <span class="page-info">Seite {{ page }} von {{ max_page }}</span>
                <form method="get" style="display:inline;">
                    <input type="hidden" name="load_mode" value="{{ load_mode }}">
                    <input type="hidden" name="usage_select" value="{{ usage_select }}">
                    <input type="hidden" name="page" value="{{ page + 1 }}">
                    <button type="submit" {% if not has_next %}disabled{% endif %}>Nächste Seite</button>
                </form>
            </div>
            <form method="get" class="filter-bar">
                <input type="hidden" name="load_mode" value="{{ load_mode }}">
                <input type="hidden" name="usage_select" value="{{ usage_select }}">
                <input type="hidden" name="page" value="{{ page }}">
                <select name="category">
                    <option value="">Kategorie</option>
                    {% for c in categories %}
                    <option value="{{ c }}" {% if c == selected_category %}selected{% endif %}>{{ c }}</option>
                    {% endfor %}
                </select>
                <select name="level">
                    <option value="">Level</option>
                    {% for l in levels %}
                    <option value="{{ l }}" {% if l == selected_level %}selected{% endif %}>{{ l }}</option>
                    {% endfor %}
                </select>
                <select name="usage">
                    <option value="">Usage</option>
                    {% for u in usages %}
                    <option value="{{ u }}" {% if u == selected_usage %}selected{% endif %}>{{ u }}</option>
                    {% endfor %}
                </select>
                <select name="supervised">
                    <option value="">Supervised?</option>
                    <option value="true" {% if selected_supervised == 'true' %}selected{% endif %}>Ja</option>
                    <option value="false" {% if selected_supervised == 'false' %}selected{% endif %}>Nein</option>
                </select>
                <input type="text" name="query" placeholder="Frage suchen..." value="{{ query }}">
                <button type="submit">Filtern</button>
                <a href="/quiz" style="margin-left:10px; color:#764ba2; text-decoration:underline; background:none; border:none;">Reset</a>
            </form>
            {% if filter_active %}
                <div class="count-bar">{{ filtered_count }} Fragen gefunden{% if filtered_count > 5 %} (zeige die ersten 5){% endif %}.</div>
            {% endif %}
            {% if warn_many %}
                <div style="color:#c53030; text-align:center; font-size:1.05rem; margin-bottom:10px;">⚠️ Achtung: Es werden sehr viele Fragen geladen ({{ total_count }}). Nutze die Filter oder blättere durch die Seiten!</div>
            {% endif %}
            <div class="quiz-list">
                {% for q in filtered_questions %}
                <div class="quiz-card-row">
                    <div class="quiz-card">
                        <div class="question">{{ q.text }}</div>
                        <div class="meta">
                            Kategorie: <b>{{ q.category if q.category else '-' }}</b> &nbsp;|
                            Level: <b>{{ q.level if q.level else '-' }}</b>
                        </div>
                        <ul class="answers">
                            {% for a in q.answers %}
                            <li class="answer{% if a.isCorrect %} correct{% endif %}">{{ a.text }}</li>
                            {% endfor %}
                        </ul>
                        {% if q.explanation %}
                        <div class="explanation">{{ q.explanation|safe }}</div>
                        {% endif %}
                        <div class="qid">ID: {{ q.id }}</div>
                        <button class="pinecone-btn" id="pinecone-btn-{{ q.id }}" onclick="pineconeSearch('{{ q.id }}', '{{ q.text|replace("'", "\\'")|replace('"', '\\"')|replace('\n', '\\n') }}')">Pinecone-Suche</button>
                        <div class="pinecone-results" id="pinecone-results-{{ q.id }}"></div>
                    </div>
                </div>
                {% endfor %}
            </div>
        </div>
    </body>
    </html>
    '''
    # --- Navigation ist jetzt direkt im Template integriert, kein Replace mehr nötig ---
    
    return render_template_string(
        quiz_html,
        filtered_questions=filtered_questions,
        categories=sorted(categories),
        levels=sorted(levels),
        usages=sorted(usages),
        supervised_vals=sorted(supervised_vals),
        selected_category=selected_category,
        selected_level=selected_level,
        selected_usage=selected_usage,
        selected_supervised=selected_supervised,
        query=query,
        filtered_count=filtered_count,
        filter_active=filter_active,
        load_mode=load_mode,
        usage_select=usage_select,
        page=page,
        max_page=max_page,
        has_prev=has_prev,
        has_next=has_next,
        warn_many=warn_many
    )

@app.route('/pinecone-upload', methods=['GET', 'POST'])
def pinecone_upload():
    message = None
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        category = request.form.get('category', '').strip()
        if not text:
            message = 'Bitte gib einen Text ein.'
        else:
            try:
                # Erstelle einen neuen Record (ID kann z.B. uuid sein)
                record_id = str(uuid.uuid4())
                record = {
                    "_id": record_id,
                    "chunk_text": text,
                    "category": category
                }
                # Upsert in Pinecone
                index.upsert_records(namespace="example-namespace", records=[record])
                message = f'✅ Eintrag erfolgreich hochgeladen! (ID: {record_id})'
            except Exception as e:
                message = f'❌ Fehler beim Hochladen: {e}'
    upload_html = '''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Pinecone Upload</title>
        <style>
            body { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin:0; }
            .container { background: white; border-radius: 20px; box-shadow: 0 20px 40px rgba(0,0,0,0.1); padding: 40px; max-width: 600px; width: 100%; margin: 40px auto; }
            h1 { text-align: center; font-size: 2.2rem; margin-bottom: 30px; background: linear-gradient(135deg, #667eea, #764ba2); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; }
            .nav { text-align: center; margin-bottom: 30px; }
            .nav a { color: #667eea; text-decoration: none; font-weight: 600; margin: 0 12px; font-size: 1.1rem; }
            form { display: flex; flex-direction: column; gap: 18px; }
            label { font-weight: 600; color: #333; }
            input[type="text"], textarea { padding: 12px 16px; border-radius: 10px; border: 2px solid #e1e5e9; font-size: 1rem; }
            textarea { min-height: 80px; }
            button { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 14px 0; border-radius: 10px; font-size: 1.1rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; }
            button:hover { box-shadow: 0 4px 12px rgba(102, 126, 234, 0.15); }
            .msg { text-align: center; margin-bottom: 18px; font-size: 1.08rem; }
            .msg.success { color: #38a169; }
            .msg.error { color: #c53030; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="nav">
                <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a> | <a href="/pinecone-upload">⬆️ Pinecone Upload</a>
            </div>
            <h1>⬆️ Pinecone Upload</h1>
            {% if message %}
                <div class="msg {% if '✅' in message %}success{% else %}error{% endif %}">{{ message }}</div>
            {% endif %}
            <form method="post">
                <label for="text">Text <span style="color:#764ba2;">*</span></label>
                <textarea name="text" id="text" required placeholder="Text für Pinecone..."></textarea>
                <label for="category">Kategorie</label>
                <input type="text" name="category" id="category" placeholder="Kategorie (optional)">
                <button type="submit">Hochladen</button>
            </form>
        </div>
    </body>
    </html>
    '''
    # --- In allen Templates die alte Nav durch das Menü ersetzen ---
    # Pinecone Upload
    upload_html = upload_html.replace('<div class="nav">\n                <a href="/">🔍 Pinecone Search</a> | <a href="/quiz">📝 Quiz Fragen</a> | <a href="/pinecone-upload">⬆️ Pinecone Upload</a>\n            </div>', MENU_CSS + MENU_HTML)
    return render_template_string(upload_html, message=message)

@app.route('/pinecone-search', methods=['POST'])
def pinecone_search():
    data = request.get_json()
    text = data.get('text', '')
    pinecone_results = []
    try:
        response = index.search(
            namespace="example-namespace",
            query={"inputs": {"text": text}, "top_k": 2},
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
    return jsonify(pinecone_results)

@app.route('/firebase-upload', methods=['GET', 'POST'])
def firebase_upload():
    message = None
    usage_value = request.form.get('usage', '') if request.method == 'POST' else ''
    questions_text = request.form.get('questions', '') if request.method == 'POST' else ''
    collection_name = request.form.get('collection', 'questions') if request.method == 'POST' else 'questions'
    if request.method == 'POST':
        try:
            questions = json.loads(questions_text)
            if not isinstance(questions, list):
                questions = [questions]
            # --- Häufigste usage bestimmen ---
            usage_counter = {}
            for q in questions:
                usages = q.get('usage', [])
                if isinstance(usages, str):
                    usages = [usages]
                for u in usages:
                    if u:
                        usage_counter[u] = usage_counter.get(u, 0) + 1
            most_common_usage = ''
            if usage_counter:
                most_common_usage = max(usage_counter, key=usage_counter.get)
            # Setze usage für alle Fragen auf häufigsten Wert (falls vorhanden)
            for q in questions:
                q['usage'] = [most_common_usage] if most_common_usage else []
                # Randomisiere Reihenfolge der answer-texts
                if 'answers' in q and isinstance(q['answers'], list):
                    random.shuffle(q['answers'])
                # Setze createdAt und inactive, falls nicht vorhanden
                if 'createdAt' not in q:
                    q['createdAt'] = firestore.SERVER_TIMESTAMP
                if 'inactive' not in q:
                    q['inactive'] = False
                # Schreibe in Firestore
                db.collection(collection_name).add(q)
            message = f'✅ {len(questions)} Frage(n) erfolgreich hochgeladen in Collection "{collection_name}"!'
        except Exception as e:
            message = f'❌ Fehler beim Hochladen: {e}'
    upload_html = f'''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Firebase Upload</title>
        <style>
            body {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin:0; }}
            .container {{ background: white; border-radius: 20px; box-shadow: 0 20px 40px rgba(0,0,0,0.1); padding: 40px; max-width: 700px; width: 100%; margin: 40px auto; }}
            h1 {{ text-align: center; font-size: 2.2rem; margin-bottom: 30px; background: linear-gradient(135deg, #667eea, #764ba2); -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text; }}
            label {{ font-weight: 600; color: #333; }}
            textarea {{ width: 100%; min-height: 180px; padding: 14px 16px; border-radius: 10px; border: 2px solid #e1e5e9; font-size: 1rem; margin-bottom: 18px; }}
            input[type="text"] {{ width: 100%; padding: 12px 16px; border-radius: 10px; border: 2px solid #e1e5e9; font-size: 1rem; margin-bottom: 18px; }}
            button {{ background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 14px 0; border-radius: 10px; font-size: 1.1rem; font-weight: 600; cursor: pointer; transition: all 0.3s ease; width: 100%; }}
            button:hover {{ box-shadow: 0 4px 12px rgba(102, 126, 234, 0.15); }}
            .msg {{ text-align: center; margin-bottom: 18px; font-size: 1.08rem; }}
            .msg.success {{ color: #38a169; }}
            .msg.error {{ color: #c53030; }}
            .usage-bar {{ background: #f1f5f9; border-left: 4px solid #764ba2; border-radius: 8px; padding: 10px 16px; margin-bottom: 18px; color: #374151; font-size: 1.08rem; display: flex; align-items: center; gap: 16px; }}
            .usage-bar input[type="text"] {{ width: auto; min-width: 120px; margin: 0; }}
            .collection-bar {{ background: #f9fafb; border-left: 4px solid #667eea; border-radius: 8px; padding: 10px 16px; margin-bottom: 18px; color: #374151; font-size: 1.08rem; display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }}
            .collection-bar input[type="text"] {{ width: auto; min-width: 120px; margin: 0; }}
            .collection-btns button {{ width: auto; margin-right: 8px; margin-bottom: 0; font-size: 1rem; padding: 10px 16px; }}
        </style>
        <script>
        function setCollection(name) {{
            document.getElementById('collection').value = name;
        }}
        function onQuestionsInput() {{
            try {{
                const val = document.getElementById('questions').value;
                const data = JSON.parse(val);
                let arr = Array.isArray(data) ? data : [data];
                let usageCount = {{}};
                arr.forEach(q => {{
                    let usages = q.usage || [];
                    if (typeof usages === 'string') usages = [usages];
                    usages.forEach(u => {{
                        if (u) usageCount[u] = (usageCount[u]||0)+1;
                    }});
                }});
                let most = Object.entries(usageCount).sort((a,b)=>b[1]-a[1])[0];
                document.getElementById('usage').value = most ? most[0] : '';
            }} catch(e) {{}}
        }}
        </script>
    </head>
    <body>
        <div class="container">
            <h1>🔥 Firebase Upload</h1>
            {{% if message %}}
                <div class="msg {{% if '✅' in message %}}success{{% else %}}error{{% endif %}}">{{{{ message }}}}</div>
            {{% endif %}}
            <form method="post">
                <div class="collection-bar">
                    <label>Collection wählen:</label>
                    <div class="collection-btns">
                        <button type="button" onclick="setCollection('questions')">questions</button>
                        <button type="button" onclick="setCollection('questions_test_run')">questions_test_run</button>
                    </div>
                    <span>oder eigener Name:</span>
                    <input type="text" name="collection_custom" id="collection_custom" placeholder="eigener Collection-Name" oninput="setCollection(this.value)">
                    <input type="hidden" name="collection" id="collection" value="{{ collection_name }}">
                </div>
                <div class="usage-bar">
                    <label for="usage">usage für alle Fragen:</label>
                    <input type="text" name="usage" id="usage" value="{{ usage_value }}" placeholder="usage (z.B. CSA)">
                </div>
                <label for="questions">Fragen (JSON-Format, Liste oder Einzelobjekt):</label>
                <textarea name="questions" id="questions" required placeholder='[\n  {{"text": "...", "answers": [...], ...}}\n]' oninput="onQuestionsInput()">{{ questions_text }}</textarea>
                <button type="submit">Hochladen</button>
            </form>
        </div>
    </body>
    </html>
    '''
    # --- In allen Templates die alte Nav durch das Menü ersetzen ---
    # Firebase Upload: Da die Nav nicht als Block existiert, Menü oben einfügen
    # (füge Menü nach <body> ein)
    upload_html = upload_html.replace('<body>', '<body>' + MENU_CSS + MENU_HTML)
    return render_template_string(upload_html, message=message, usage_value=usage_value, questions_text=questions_text)

if __name__ == '__main__':
    app.run(debug=True) 