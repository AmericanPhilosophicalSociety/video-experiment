from nltk.tokenize import word_tokenize
from sentence_transformers import SentenceTransformer


model = SentenceTransformer("all-MiniLM-L6-v2")

def generate_embeddings(text, model=model, chunksize=200, overlap=50):
    """
    Generate embeddings from a text string. Default params assume
    a model with a max token size of 256. Adjust chunksize up for
    larger models.
    """
    text = word_tokenize(text)
    chunks = []
    for i in range(0, len(text), chunksize - overlap):
        chunk = text[i:i + chunksize]
        chunk = ' '.join(chunk)
        embeddings = model.encode(chunk)
        chunks.append(embeddings)

    return chunks


def encode_vector(query):
    return model.encode(query)
