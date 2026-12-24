package com.shop.catalog;

import java.util.ArrayList;
import java.util.List;

public class Category {
    private final String name;
    private final List<Category> children = new ArrayList<>();

    public Category(String name) {
        this.name = name;
    }

    public Category add(Category child) {
        children.add(child);
        return this;
    }

    public int depth() {
        int deepest = 0;
        for (Category child : children) {
            deepest = Math.max(deepest, child.depth());
        }
        return deepest + 1;
    }

    public String name() {
        return name;
    }
}
