from pinecone import Pinecone, ServerlessSpec, CloudProvider, AwsRegion

# Your Pinecone API key
api_key = "pcsk_3RRGaT_B6aeVABa8oMtBZLVuFfhmHkLFCbMbzixqXJatUAsQYXRpFMD4uEMDsP5fZQUE4J"

# Initialize Pinecone client
pc = Pinecone(api_key=api_key)

# Create index name
index_name = "developer-quickstart-py"

# Create index that is integrated with an embedding model hosted by Pinecone
# With integrated models, you upsert and search with text and have Pinecone generate vectors automatically
if not pc.has_index(index_name):
    index_config = pc.create_index_for_model(
        name=index_name,
        cloud=CloudProvider.AWS,
        region=AwsRegion.US_EAST_1,
        embed={
            "model": "llama-text-embed-v2",
            "field_map": {"text": "chunk_text"}
        }
    )
    index_host = index_config.host
else:
    index_host = pc.describe_index(index_name).host

# Sample records to upsert
records = [
    { "_id": "rec1", "chunk_text": "The Eiffel Tower was completed in 1889 and stands in Paris, France.", "category": "history" },
    { "_id": "rec2", "chunk_text": "Photosynthesis allows plants to convert sunlight into energy.", "category": "science" },
    { "_id": "rec3", "chunk_text": "Albert Einstein developed the theory of relativity.", "category": "science" },
    { "_id": "rec4", "chunk_text": "The mitochondrion is often called the powerhouse of the cell.", "category": "biology" },
    { "_id": "rec5", "chunk_text": "The Great Wall of China is one of the most impressive architectural feats in human history.", "category": "history" }
]

# Target the index using the host
index = pc.Index(host=index_host)

# Upsert the records into a namespace
index.upsert_records(namespace="example-namespace", records=records)

print(f"Successfully upserted {len(records)} records to index '{index_name}'")