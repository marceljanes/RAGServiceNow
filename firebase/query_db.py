import firebase_admin
from firebase_admin import credentials, firestore
import uuid
import time

# Initialize Firebase Admin SDK
cred = credentials.Certificate('./cred.json')
firebase_admin.initialize_app(cred)

db = firestore.client()

def copy_and_fix_records():
    try:
        docs = db.collection("questions").stream()
        copied_records = []
        batch = db.batch()  # Use batch for atomic writes

        for doc in docs:
            data = doc.to_dict()
            answers = data.get("answers", [])
            updated = False

            new_answers = []
            for answer in answers:
                if "correct" in answer:
                    answer["isCorrect"] = answer.pop("correct")
                    updated = True
                new_answers.append(answer)

            if updated:
                new_doc_id = str(uuid.uuid4())  # Generate a new unique ID
                data["answers"] = new_answers
                new_doc_ref = db.collection("questions").document(new_doc_id)
                batch.set(new_doc_ref, data)
                copied_records.append((doc.id, new_doc_id))
                print(f"Scheduled copy: {doc.id} -> {new_doc_id}")

        # Commit batch write
        batch.commit()
        print("Batch commit complete.")

        # Introduce a delay before fetching new documents
        time.sleep(2)

        # Verify new records exist
        for old_id, new_id in copied_records:
            new_doc = db.collection("questions").document(new_id).get()
            if new_doc.exists:
                print(f"Verified new record exists: {new_id}")
            else:
                print(f"ERROR: New record {new_id} was not found in Firestore!")

        if copied_records:
            print("Records copied successfully:")
            for old_id, new_id in copied_records:
                print(f"Old ID: {old_id} -> New ID: {new_id}")
        else:
            print("No records needed copying.")

    except Exception as e:
        print(f"An error occurred: {e}")

def get_records_with_correct():
    try:
        docs = db.collection("questions").stream()
        incorrect_records = []

        for doc in docs:
            data = doc.to_dict()
            answers = data.get("answers", [])
            for answer in answers:
                if "correct" in answer:
                    incorrect_records.append(doc.id)
                    
                    break  # No need to check further if one incorrect key is found

        if incorrect_records:
            print("Documents with 'correct' key:")
            for doc_id in incorrect_records:
                print(f"Doc ID: {doc_id}")

        else:
            print("No records with 'correct' key found.")

        return incorrect_records
    except Exception as e:
        print(f"An error occurred: {e}")
        return []

# Run the function

get_records_with_correct()