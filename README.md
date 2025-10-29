# 🧪 Benchmark BDD (SQLite / PostgreSQL / MySQL)

Ce projet permet de **comparer les performances** de trois systèmes de base de données :  
**SQLite**, **PostgreSQL** et **MySQL**, à travers plusieurs scénarios de test.

---

## ⚙️ Fonctionnalités

Le script mesure et compare les temps d’exécution pour :

- **Insertion massive** de 5 000 000 lignes (via deux fichiers excel `a.csv` & `b.csv` à générer)
- **Requêtes simples** (`SELECT *`)  
- **Filtres booléens** (`WHERE is_active = TRUE / FALSE`)  
- **Tri** (`ORDER BY nom ASC/DESC`)  
- **Jointures** (`JOIN a + b`)  
- **Mises à jour massives** (`UPDATE`)  
- **Création d’index** et re-tests après indexation  

Une interface CLI permet d’exécuter les tests individuellement ou de lancer la **suite complète (1→10)** avec génération automatique d’un fichier de résultats.

---

## 🧩 Technologies utilisées

- **Python 3.8+**
- **SQLite**
- **PostgreSQL**
- **MySQL**

---

## 📦 Installation des dépendances

Avant de lancer le script, installe les bibliothèques nécessaires :

```bash
pip install psycopg2-binary mysql-connector-python
```
---

## 📊 Résumé des observations

- **SQLite** → Très rapide sur les insertions et les mises à jour mais fichier .db (local)
- **PostgreSQL** → Excellent sur les tris, jointures et l’indexation
- **MySQL** → Performances globales stables et équilibrées

---

## 📝 Fichier de sortie

Le fichier `benchmark_full_run.log` contient tous les résultats chronométrés :
- Temps d’exécution
- Nombre de lignes affectées
- Comparatifs avant/après indexation