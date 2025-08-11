from pinecone import Pinecone

# Use the same API key and index host as in main.py
api_key = "pcsk_3RRGaT_B6aeVABa8oMtBZLVuFfhmHkLFCbMbzixqXJatUAsQYXRpFMD4uEMDsP5fZQUE4J"
index_host = "developer-quickstart-py-8773451.svc.aped-4627-b74a.pinecone.io"



pc = Pinecone(api_key=api_key)

# To get the unique host for an index, 
# see https://docs.pinecone.io/guides/manage-data/target-an-index
index = pc.Index(host=index_host)


results = index.search(
    namespace="example-namespace", 
    query={
        "inputs": {"text": "Best scientist in the world"}, 
        "top_k": 2
    },
    fields=["category", "chunk_text"]
)

print(results)