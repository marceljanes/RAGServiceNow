#!/usr/bin/env python3
"""
Redis Status und Management Tool für ServiceNow Quiz App
"""
import redis
import json
import time
from datetime import datetime

def get_redis_info():
    """Zeigt Redis Status und Cache Informationen"""
    try:
        r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        r.ping()
        
        print("🎯 REDIS STATUS")
        print("=" * 50)
        
        # Redis Info
        info = r.info()
        print(f"✅ Redis Version: {info['redis_version']}")
        print(f"📊 Memory Used: {info['used_memory_human']}")
        print(f"🔗 Connected Clients: {info['connected_clients']}")
        print(f"⏱️  Uptime: {info['uptime_in_seconds']} seconds")
        
        # Cache Keys
        print("\n🗂️  CACHE KEYS")
        print("=" * 50)
        
        all_keys = r.keys("*")
        if all_keys:
            for key in sorted(all_keys):
                ttl = r.ttl(key)
                size = len(r.get(key) or "")
                
                if ttl > 0:
                    print(f"🔑 {key[:30]:<30} | TTL: {ttl:>4}s | Size: {size:>6} bytes")
                else:
                    print(f"🔑 {key[:30]:<30} | TTL:   ∞  | Size: {size:>6} bytes")
        else:
            print("📭 Keine Cache-Keys gefunden")
        
        # Spezielle App-Keys
        print("\n📦 APP-SPEZIFISCHE CACHES")
        print("=" * 50)
        
        app_keys = [
            'questions:all',
            'stats:*'
        ]
        
        for pattern in app_keys:
            keys = r.keys(pattern)
            for key in keys:
                try:
                    data = json.loads(r.get(key))
                    if isinstance(data, list):
                        print(f"📋 {key}: {len(data)} Fragen gespeichert")
                    else:
                        print(f"📋 {key}: {type(data).__name__} gespeichert")
                except:
                    print(f"📋 {key}: Binary/String data")
        
        return True
        
    except redis.ConnectionError:
        print("❌ REDIS NICHT ERREICHBAR")
        print("Starte Redis mit: brew services start redis")
        return False
    except Exception as e:
        print(f"❌ FEHLER: {e}")
        return False

def clear_app_cache():
    """Leert alle App-bezogenen Caches"""
    try:
        r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        r.ping()
        
        patterns = ["questions:*", "stats:*", "*questions*"]
        total_deleted = 0
        
        for pattern in patterns:
            keys = r.keys(pattern)
            if keys:
                r.delete(*keys)
                total_deleted += len(keys)
                print(f"🗑️  Gelöscht: {len(keys)} Keys für Pattern '{pattern}'")
        
        print(f"✅ CACHE GELEERT: {total_deleted} Keys insgesamt gelöscht")
        return True
        
    except Exception as e:
        print(f"❌ FEHLER beim Leeren: {e}")
        return False

def warm_cache():
    """Simuliert Cache-Warming (würde normalerweise von der App gemacht)"""
    print("🔥 CACHE WARMING")
    print("Normalerweise würde die Flask-App den Cache beim ersten Zugriff füllen.")
    print("Besuche /quiz um den Cache zu füllen.")

if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        command = sys.argv[1]
        
        if command == "status":
            get_redis_info()
        elif command == "clear":
            clear_app_cache()
        elif command == "warm":
            warm_cache()
        else:
            print("Verfügbare Befehle: status, clear, warm")
    else:
        get_redis_info()
