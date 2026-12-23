package com.niefeng.groqvoice

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView

data class TranslationEntry(
    val code: String,
    val label: String,
    val text: String
)

class TranslationAdapter(
    private val onCopy: (TranslationEntry) -> Unit,
    private val onShare: (TranslationEntry) -> Unit
) : RecyclerView.Adapter<TranslationAdapter.CardViewHolder>() {

    private val items = mutableListOf<TranslationEntry>()

    fun submit(newItems: List<TranslationEntry>) {
        items.clear()
        items.addAll(newItems)
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): CardViewHolder {
        val view = LayoutInflater.from(parent.context)
            .inflate(R.layout.item_translation_card, parent, false)
        return CardViewHolder(view)
    }

    override fun onBindViewHolder(holder: CardViewHolder, position: Int) {
        val entry = items[position]
        holder.tvLangLabel.text = entry.label
        holder.tvTranslation.text = entry.text
        holder.tvTranslation.textDirection =
            if (entry.code == "ar") View.TEXT_DIRECTION_RTL else View.TEXT_DIRECTION_LTR
        holder.itemView.setOnClickListener { onCopy(entry) }
        holder.btnShare.setOnClickListener { onShare(entry) }
    }

    override fun getItemCount(): Int = items.size

    class CardViewHolder(view: View) : RecyclerView.ViewHolder(view) {
        val tvLangLabel: TextView = view.findViewById(R.id.tvLangLabel)
        val tvTranslation: TextView = view.findViewById(R.id.tvTranslation)
        val btnShare: Button = view.findViewById(R.id.btnShare)
    }
}
